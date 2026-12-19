from typing import Any, Protocol

from pydantic import BaseModel, Field


# 模型想调用的工具
class ToolCall(BaseModel):
    id: str = Field(min_length=1, max_length=191, pattern=r"\S")
    name: str = Field(min_length=1, max_length=191, pattern=r"\S")
    arguments: str


class ModelRequest(BaseModel):
    messages: list[dict[str, Any]] = Field(min_length=1)
    tools: list[dict[str, Any]] = Field(default_factory=list)
    max_output_tokens: int = Field(default=2000, gt=0)


class ModelResponse(BaseModel):
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str
    # usage 记录模型返回的 Token 用量，未知时保留 None。
    usage: dict[str, int] | None = None


class LLMClient(Protocol):
    # 等待异步网络 I/O 时，协程可以交还控制权，让事件循环调度其他任务。
    async def chat(self, request: ModelRequest) -> ModelResponse: ...
