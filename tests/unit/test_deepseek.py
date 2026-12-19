import json

import httpx2
import pytest

from mini_agent.config import Settings
from mini_agent.errors import ModelError, ResponseError
from mini_agent.llm.base import ModelRequest
from mini_agent.llm.deepseek import DeepSeekClient
from mini_agent.llm.parser import parse_response


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "text",
        "tool",
        "empty",
        "401",
        "402",
        "429",
        "503",
        "timeout",
        "duplicate",
        "missing",
        "blank",
        "network",
    ],
)
async def test_adapter(monkeypatch, case):
    settings = Settings(
        _env_file=None,
        llm_provider="deepseek",
        deepseek_api_key="example-only",
        deepseek_model="deepseek-flash",
        llm_timeout_seconds=30,
    )
    seen = []

    async def send(self, request, **kwargs):
        seen.append(request)
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        assert body["max_tokens"] == 64
        assert body["model"] == "deepseek-flash"
        assert ("tools" in body) == (case in ("tool", "duplicate"))
        if case == "timeout":
            raise httpx2.ReadTimeout("example-only", request=request)
        if case == "network":
            raise httpx2.ConnectError("example-only", request=request)
        if case.isdigit():
            return httpx2.Response(
                int(case), json={"error": {"message": "example-only"}}, request=request
            )
        msg = {"role": "assistant", "content": "OK"}
        reason = "stop"
        if case == "missing":
            reason = "tool_calls"
        if case == "blank":
            msg["content"] = "  "
        if case in ("tool", "duplicate"):
            reason = "tool_calls"
            msg.update(
                content=None,
                tool_calls=[
                    {
                        "type": "function",
                        "id": "c1",
                        "function": {"name": "calc", "arguments": "{}"},
                    }
                ]
                * (2 if case == "duplicate" else 1),
            )
        data = {
            "id": "r",
            "object": "chat.completion",
            "created": 1,
            "model": "deepseek-flash",
            "choices": []
            if case == "empty"
            else [{"index": 0, "message": msg, "finish_reason": reason}],
        }
        if case == "text":
            data["usage"] = {
                "prompt_tokens": 2,
                "completion_tokens": 1,
                "total_tokens": 3,
            }
        return httpx2.Response(200, json=data, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "send", send)
    client = DeepSeekClient(settings)
    req = ModelRequest(
        messages=[{"role": "user", "content": "hi"}], max_output_tokens=64
    )
    if case in ("tool", "duplicate"):
        req.tools = [{"type": "function", "function": {"name": "calc"}}]
    try:
        if case in ("text", "tool"):
            result = await client.chat(req)
            if case == "text":
                assert result.content == "OK" and result.usage["total_tokens"] == 3
            else:
                assert result.tool_calls[0].id == "c1" and result.usage is None
        else:
            with pytest.raises(
                ResponseError
                if case in ("duplicate", "missing", "blank")
                else ModelError
            ) as error:
                parse_response(await client.chat(req))
            assert "example-only" not in str(error.value)
            expected = {
                "401": "身份验证失败",
                "402": "余额不足",
                "429": "请求过于频繁",
                "503": "请求失败",
                "timeout": "请求超时",
                "network": "网络连接",
                "empty": "数据格式异常",
                "duplicate": "重复的工具调用 ID",
                "missing": "没有提供工具调用信息",
                "blank": "没有返回回答",
            }
            assert expected[case] in str(error.value)
            if case.isdigit():
                assert case in str(error.value)
        assert len(seen) == 1
    finally:
        await client.close()


def test_retry_after_values():
    from mini_agent.llm.deepseek import retry_after

    assert retry_after("5") == 5
    assert retry_after("Mon, 01 Jan 2001 00:00:00 GMT") == 0
    assert retry_after("broken") is None
    assert retry_after("NaN") is None
