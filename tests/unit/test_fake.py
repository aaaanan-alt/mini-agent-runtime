import pytest

from mini_agent.llm.base import LLMClient, ModelRequest, ModelResponse, ToolCall
from mini_agent.llm.fake import FakeLLMClient

pytestmark = pytest.mark.asyncio


@pytest.fixture
def request_data():
    return ModelRequest(messages=[{"role": "user", "content": "2+3"}])


@pytest.fixture
def answer():
    return ModelResponse(content="5", finish_reason="stop")


async def test_two_rounds(request_data, answer):
    call = ToolCall(id="c1", name="calculator", arguments='{"expression":"2+3"}')
    first = ModelResponse(tool_calls=[call], finish_reason="tool_calls")
    fake = FakeLLMClient([first, answer])
    client: LLMClient = fake
    assert (await client.chat(request_data)).tool_calls == [call]
    request_data.messages.extend(
        [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": call.name, "arguments": call.arguments},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": "5"},
        ]
    )
    assert await client.chat(request_data) == answer
    assert len(fake.requests[0].messages) == 1
    assert fake.requests[1].messages[-1]["tool_call_id"] == "c1"


@pytest.mark.parametrize("count", [0, 2])
async def test_exhaustion(request_data, answer, count):
    fake = FakeLLMClient(answer for _ in range(count))
    for _ in range(count):
        assert await fake.chat(request_data) == answer
    with pytest.raises(AssertionError, match=f"第 {count + 1} 次"):
        await fake.chat(request_data)
    assert len(fake.requests) == count + 1


async def test_timeout_then_success(request_data, answer):
    fake = FakeLLMClient([TimeoutError("模拟超时"), answer])
    with pytest.raises(TimeoutError):
        await fake.chat(request_data)
    assert await fake.chat(request_data) == answer
    assert len(fake.requests) == 2


async def test_snapshots(request_data, answer):
    answer.usage = {"total_tokens": 10}
    fake = FakeLLMClient([answer, answer])
    result = await fake.chat(request_data)
    result.content = "修改"
    result.usage["total_tokens"] = 99
    request_data.messages[0]["content"] = "修改"
    assert fake.requests[0].messages[0]["content"] == "2+3"
    second = await fake.chat(request_data)
    assert second.content == "5"
    assert second.usage == {"total_tokens": 10}


async def test_independent_clients(request_data, answer):
    a, b = FakeLLMClient([answer]), FakeLLMClient([answer])
    await a.chat(request_data)
    assert not b.requests
    assert await b.chat(request_data) == answer
