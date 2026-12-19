import asyncio
import json
from random import uniform
from time import monotonic

from mini_agent.agent.context import Context
from mini_agent.agent.limits import Limits
from mini_agent.errors import Limit, ModelError, TransientModelError
from mini_agent.llm.base import LLMClient
from mini_agent.llm.parser import FinalAnswer, ResponseError, parse_response
from mini_agent.tools import defaults, execute, fingerprint
from mini_agent.trace import trace


class Runtime:
    def __init__(
        self,
        store,
        client: LLMClient,
        registry=None,
        limits=None,
        jitter=uniform,
        sleep=asyncio.sleep,
    ):
        self.store = store
        self.client = client
        self.registry = registry or defaults(store.settings.tool_timeout_seconds)
        self.jitter = jitter
        self.limits = limits or Limits.from_settings(store.settings)
        self.sleep = sleep

    async def decide(self, run, request, deadline):

        run["model_rounds"] += 1
        for attempt in range(self.limits.retries + 1):
            run["model_attempts"] += 1
            if not await self.store.update(run, "model"):
                raise ModelError("任务已结束，不能继续请求模型")
            start = monotonic()
            await trace(
                self.store,
                run,
                "MODEL_STARTED",
                attempt=attempt + 1,
                round=run["model_rounds"],
            )
            known = run["usage_known"]
            run["usage_known"] = 0
            try:
                async with asyncio.timeout(self.limits.request_seconds):
                    response = await self.client.chat(request)
                run["usage_known"] = known
                break
            except (TransientModelError, TimeoutError) as exc:
                run["usage_known"] = 0
                if attempt == self.limits.retries:
                    raise ModelError("模型重试次数已用完") from None
                delay = max(
                    2**attempt + self.jitter(0, 0.25),
                    getattr(exc, "retry_after", None) or 0,
                )
                if asyncio.get_running_loop().time() + delay >= deadline:
                    raise Limit("RUN_TIMEOUT") from None
                await trace(
                    self.store,
                    run,
                    "MODEL_RETRY",
                    "retry",
                    start=start,
                    delay_ms=round(delay * 1000),
                )
                await self.sleep(delay)
        usage = response.usage or {}
        if not {"prompt_tokens", "completion_tokens"} <= usage.keys():
            run["usage_known"] = 0
        run["input_tokens"] += usage.get("prompt_tokens", 0)
        run["output_tokens"] += usage.get("completion_tokens", 0)
        await self.store.update(run, "parse")
        decision = parse_response(response)
        await trace(
            self.store,
            run,
            "MODEL_FINISHED",
            start=start,
            decision="answer" if isinstance(decision, FinalAnswer) else "tools",
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )
        return decision

    async def loop(self, run):
        deadline = asyncio.get_running_loop().time() + self.limits.seconds
        context = await Context.open(self.store, run)
        messages = [{"role": "user", "content": run["user_input"]}]
        last = None
        repeats = 0
        for _ in range(self.limits.rounds):
            request = await context.build(
                messages,
                self.registry.schemas(),
                self.client,
                self.limits.request_seconds,
            )
            decision = await self.decide(run, request, deadline)
            if isinstance(decision, FinalAnswer):
                return decision.content
            if run["tool_call_count"] + len(decision.calls) > self.limits.calls:
                raise Limit("TOOL_LIMIT")
            declaration = {
                "role": "assistant",
                "content": decision.content,
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": c.arguments},
                    }
                    for c in decision.calls
                ],
            }
            if not await self.store.update(run, "tools", message=declaration):
                raise ModelError("任务已结束，不能执行工具")
            messages.append(declaration)
            signature = []
            for call in decision.calls:
                run["tool_call_count"] += 1
                start = monotonic()
                label = call.name if call.name in self.registry.tools else "unknown"
                await trace(
                    self.store, run, "TOOL_STARTED", call_id=call.id, tool=label
                )
                msg = await execute(self.store, self.registry, run, call)
                data = json.loads(msg["content"])
                await trace(
                    self.store,
                    run,
                    "TOOL_FINISHED",
                    "ok" if data["ok"] else "error",
                    start=start,
                    call_id=call.id,
                    tool=label,
                    error_code=data.get("error_code"),
                )
                messages.append(msg)
                signature.append((call.name, fingerprint(call), msg["content"]))
            repeats = repeats + 1 if signature == last else 1
            if repeats >= self.limits.unchanged:
                raise Limit("NO_PROGRESS")
            last = signature
        raise Limit("ROUND_LIMIT")

    async def process(self, run):
        try:
            async with asyncio.timeout(self.limits.seconds):
                answer = await self.loop(run)
        except asyncio.CancelledError:
            await self.store.update(run, status="INTERRUPTED", error="CANCELLED")
            raise
        except TimeoutError:
            await self.store.update(run, status="LIMIT_REACHED", error="RUN_TIMEOUT")
        except Limit as exc:
            await self.store.update(run, status="LIMIT_REACHED", error=str(exc))
        except ResponseError:
            await self.store.update(run, status="FAILED", error="RESPONSE_ERROR")
        except ModelError:
            await self.store.update(run, status="FAILED", error="MODEL_ERROR")
        except Exception:
            await self.store.update(run, status="FAILED", error="INTERNAL_ERROR")
        else:
            await self.store.update(run, status="COMPLETED", answer=answer)
