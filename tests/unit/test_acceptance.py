import json

import pytest

from mini_agent.agent.context import extract
from mini_agent.llm.base import ModelRequest
from mini_agent.llm.demo import DemoClient


def test_constraint_survives():
    text = "开头" + "甲" * 500 + "。禁止删除数据。" + "乙" * 500 + "末尾"
    summary = extract([(2, [{"content": text}, {"content": "确认"}])], "")
    assert all(k in summary for k in ["开头", "禁止删除数据", "末尾"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "q,action",
    [
        ("帮我写周报并加个待办", "todo"),
        ("请把提交周报加入待办清单", "todo"),
        ("广州明天会下雨吗？下雨的话记得提醒我带伞", "weather"),
        ("帮我查广州明天天气，如果没下雨就提醒我带伞", "weather"),
    ],
)
async def test_examples(q, action):
    msgs = [{"role": "system", "content": "2026-12-19"}, {"role": "user", "content": q}]
    client = DemoClient()
    result = await client.chat(ModelRequest(messages=msgs))
    assert result.tool_calls[0].name == action
    if action == "weather":
        msgs.append(
            {
                "role": "tool",
                "content": json.dumps(
                    {
                        "ok": True,
                        "data": {"city": "广州", "date": "2026-12-20", "weather": "雨"},
                    }
                ),
            }
        )
        result = await client.chat(ModelRequest(messages=msgs))
        assert bool(result.tool_calls) == ("没下雨" not in q)
