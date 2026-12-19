import pytest
from pydantic import ValidationError

from mini_agent.llm.base import LLMClient, ModelRequest, ModelResponse, ToolCall


class TextClient:
    async def chat(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(content="5", finish_reason="stop")


class ToolClient:
    async def chat(self, request: ModelRequest) -> ModelResponse:
        call = ToolCall(id="c1", name="calculator", arguments='{"expression":"2+3"}')
        return ModelResponse(tool_calls=[call], finish_reason="tool_calls")


def make_request() -> ModelRequest:
    return ModelRequest(messages=[{"role": "user", "content": "2+3"}])


async def ask(client: LLMClient) -> ModelResponse:
    return await client.chat(make_request())


@pytest.mark.asyncio
async def test_clients_are_interchangeable():
    text = await ask(TextClient())
    tool = await ask(ToolClient())
    assert text.content == "5"
    assert text.tool_calls == []
    assert tool.content is None
    assert tool.finish_reason == "tool_calls"
    assert tool.tool_calls[0].name == "calculator"
    assert tool.tool_calls[0].id == "c1"


def test_empty_messages_rejected():
    with pytest.raises(ValidationError, match="messages"):
        ModelRequest(messages=[])


@pytest.mark.parametrize("limit", [0, -1])
def test_nonpositive_budget_rejected(limit):
    with pytest.raises(ValidationError, match="max_output_tokens"):
        ModelRequest(messages=make_request().messages, max_output_tokens=limit)


@pytest.mark.parametrize("field", ["id", "name"])
@pytest.mark.parametrize("value", ["", "   "])
def test_blank_tool_identity_rejected(field, value):
    data = {"id": "c1", "name": "calculator", "arguments": "{}"}
    data[field] = value
    with pytest.raises(ValidationError) as exc:
        ToolCall(**data)
    assert exc.value.errors()[0]["loc"] == (field,)


def test_invalid_json_preserved_for_tool_error_handling():
    call = ToolCall(id="c1", name="calculator", arguments="{")
    assert call.arguments == "{"


def test_default_lists_are_isolated():
    request = make_request()
    request.tools.append({"type": "function"})
    assert make_request().tools == []
    response = ModelResponse(finish_reason="tool_calls")
    response.tool_calls.append(ToolCall(id="c1", name="todo", arguments="{}"))
    assert ModelResponse(finish_reason="stop").tool_calls == []
