import asyncio
import json

from pydantic import ValidationError

from mini_agent.db.common import digest
from mini_agent.db.repositories.messages import append
from mini_agent.db.repositories.tools import guard, lookup, record
from mini_agent.errors import ToolError


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)


def fingerprint(call):
    try:
        normalized = encode(json.loads(call.arguments))
        return digest(normalized)
    except (ValueError, RecursionError):
        return digest(call.arguments)


def failure(code, message):
    return {"ok": False, "error_code": code, "message": message}


def reuse(old, call, hashed):
    if old["arguments_hash"] != hashed or old["tool_name"] != call.name:
        raise ValueError("工具调用 ID 冲突")
    return old["result"]


async def execute(store, reg, run, call):
    tool = reg.tools.get(call.name)
    hashed = fingerprint(call)
    rid = run["id"]
    async with store.read() as db:
        cached = await lookup(db, rid, call.id)
    result = None
    if cached:
        reuse(cached, call, hashed)
    elif not tool:
        result = failure("UNKNOWN_TOOL", "工具不存在，请选择已注册的工具")
    else:
        try:
            args = tool.params.model_validate_json(call.arguments)
            if not tool.transactional:
                async with asyncio.timeout(tool.timeout):
                    result = {"ok": True, "data": await tool.handler(args)}
        except ValidationError:
            result = failure(
                "INVALID_ARGS", "参数不符合工具定义，请检查 JSON、字段及类型"
            )
        except ToolError as exc:
            result = failure("TOOL_ERROR", str(exc))
        except TimeoutError:
            result = failure("TOOL_TIMEOUT", "工具执行超时")
        except Exception:
            result = failure("TOOL_ERROR", "工具执行失败")

    async with store.write() as db:
        await guard(db, run)
        old = await lookup(db, rid, call.id)
        if old:
            content = reuse(old, call, hashed)
        else:
            try:
                async with db.begin_nested():
                    if result is None:
                        async with asyncio.timeout(tool.timeout):
                            result = {
                                "ok": True,
                                "data": await tool.handler(args, db, run),
                            }
                    content = encode(result)
                    if tool and len(content) > tool.max_chars:
                        raise ToolError("结果过长，请缩小查询范围")
            except (ToolError, TimeoutError) as exc:
                result = (
                    failure("TOOL_ERROR", str(exc))
                    if isinstance(exc, ToolError)
                    else failure("TOOL_TIMEOUT", "工具执行超时")
                )
                content = encode(result)
            await record(db, run, call, hashed, result, content)
        msg = {"role": "tool", "tool_call_id": call.id, "content": content}
        await append(db, run, msg)
        return msg
