from dataclasses import dataclass

from mini_agent.errors import ResponseError as ResponseError
from mini_agent.llm.base import ModelResponse, ToolCall


@dataclass
class FinalAnswer:
    content: str


@dataclass
class ToolRequest:
    calls: list[ToolCall]
    content: str | None = None


def parse_response(response: ModelResponse) -> FinalAnswer | ToolRequest:
    reason = response.finish_reason
    calls = response.tool_calls

    if reason == "length":
        raise ResponseError("模型输出被截断，不能直接使用。")
    if reason not in {"stop", "tool_calls"}:
        raise ResponseError("模型未正常结束，无法继续执行。")

    if calls:
        if len({call.id for call in calls}) != len(calls):
            raise ResponseError("模型返回了重复的工具调用 ID。")
        return ToolRequest(calls=calls, content=response.content)

    if reason == "tool_calls":
        raise ResponseError("模型要求调用工具，但没有提供工具调用信息。")
    if not response.content or not response.content.strip():
        raise ResponseError("模型没有返回回答或工具调用信息。")

    return FinalAnswer(content=response.content)
