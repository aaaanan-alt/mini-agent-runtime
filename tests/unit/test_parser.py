import pytest

from mini_agent.llm.base import ModelResponse, ToolCall
from mini_agent.llm.parser import (
    FinalAnswer,
    ResponseError,
    ToolRequest,
    parse_response,
)


def call(key):
    return ToolCall(id=key, name="calculator", arguments='{"expression":"2+3"}')


def test_final():
    text = "  结果为 5。\n"
    assert parse_response(
        ModelResponse(content=text, finish_reason="stop")
    ) == FinalAnswer(text)


@pytest.mark.parametrize("reason", ["stop", "tool_calls"])
@pytest.mark.parametrize("text", [None, "我来计算。"])
def test_tool_priority(reason, text):
    calls = [call("z"), call("a")]
    response = ModelResponse(content=text, finish_reason=reason, tool_calls=calls)
    assert parse_response(response) == ToolRequest(calls, text)


@pytest.mark.parametrize(
    "reason,text,ids",
    [
        ("length", "未完成", []),
        ("length", None, ["a"]),
        ("content_filter", "部分", ["b"]),
        ("unknown", "回答", []),
        ("stop", None, []),
        ("stop", "  ", []),
        ("tool_calls", "准备调用", []),
        ("tool_calls", None, ["a", "a"]),
    ],
)
def test_invalid(reason, text, ids):
    response = ModelResponse(
        content=text, finish_reason=reason, tool_calls=[call(i) for i in ids]
    )
    with pytest.raises(ResponseError):
        parse_response(response)
