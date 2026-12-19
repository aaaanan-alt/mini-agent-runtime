import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    omit,
)
from pydantic import ValidationError

from mini_agent.config import Settings
from mini_agent.errors import ModelError, TransientModelError
from mini_agent.llm.base import (
    ModelRequest,
    ModelResponse,
    ToolCall,
)


def retry_after(value):
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0, seconds) if math.isfinite(seconds) else None


class DeepSeekClient:
    def __init__(self, settings: Settings):
        key = settings.deepseek_api_key

        if settings.llm_provider != "deepseek" or not key:
            raise ValueError(
                "请将 LLM_PROVIDER 设为 deepseek，并配置 DEEPSEEK_API_KEY。"
            )

        self.model = settings.deepseek_model

        self.client = AsyncOpenAI(
            api_key=key.get_secret_value().strip(),
            base_url="https://api.deepseek.com",
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
            # 	SDK 自动重试次数
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self) -> None:
        await self.client.close()
        # 模型 SDK 底层维护 HTTP 客户端和网络连接等资源。当应用关闭时，我们需要释放这些资源。

    async def chat(self, request: ModelRequest) -> ModelResponse:
        try:
            # 真正调用大模型的核心办法，需要重点理解
            result = await self.client.chat.completions.create(
                model=self.model,
                messages=request.messages,
                tools=request.tools or omit,
                max_tokens=request.max_output_tokens,
                extra_body={"thinking": {"type": "disabled"}},
            )

            choice = result.choices[0]
            message = choice.message
            # 处理模型调用工具情况
            calls = [
                ToolCall(
                    id=c.id,
                    name=c.function.name,
                    arguments=c.function.arguments,
                )
                for c in message.tool_calls or []
            ]

            usage = result.usage

            response = ModelResponse(
                content=message.content,
                tool_calls=calls,
                finish_reason=choice.finish_reason,
                usage=None
                if usage is None
                else {
                    "prompt_tokens": usage.prompt_tokens,
                    "completion_tokens": usage.completion_tokens,
                    "total_tokens": usage.total_tokens,
                },
            )

            return response

        except APITimeoutError:
            raise TransientModelError("DeepSeek 请求超时，请稍后重试。") from None

        except APIStatusError as exc:
            hint = {
                401: "身份验证失败，请检查 API 密钥。",
                402: "账户余额不足，请检查账户余额。",
                429: "请求过于频繁，请稍后重试。",
            }.get(exc.status_code, "请求失败，请检查服务状态和请求参数。")
            message = f"DeepSeek {hint}（HTTP {exc.status_code}）"
            if exc.status_code == 429 or 500 <= exc.status_code < 600:
                raise TransientModelError(
                    message, retry_after(exc.response.headers.get("retry-after"))
                ) from None
            raise ModelError(message) from None

        except APIConnectionError:
            raise TransientModelError("DeepSeek 请求失败，请检查网络连接。") from None
        except APIError:
            raise ModelError("DeepSeek 请求失败，请检查网络连接和服务状态。") from None

        except (IndexError, AttributeError, TypeError, ValidationError):
            raise ModelError("DeepSeek 返回的数据格式异常，无法解析。") from None
