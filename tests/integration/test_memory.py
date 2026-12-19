import pytest

from mini_agent.agent.budget import estimate
from mini_agent.agent.context import Context
from mini_agent.db.common import digest, now, uid
from mini_agent.db.models import messages, runs, sessions
from mini_agent.errors import Limit, ModelError


async def seed(store):
    sid = await store.create("alice")
    rows = []
    history = []
    for i in range(200):
        text = "我叫小许" if i == 0 else f"第{i}次合成测试数据"
        rid = uid()
        rows.append(
            dict(
                id=rid,
                session_id=sid,
                sequence=i + 1,
                user_input=text,
                input_hash=digest(text),
                status="COMPLETED",
                created_at=now(),
                final_answer="收到",
            )
        )
        for role, content in [("user", text), ("assistant", "收到")]:
            history.append(
                dict(
                    id=uid(),
                    run_id=rid,
                    session_id=sid,
                    sequence=len(history) + 1,
                    role=role,
                    content=content,
                    created_at=now(),
                )
            )
    async with store.write() as db:
        await db.execute(runs.insert(), rows)
        await db.execute(messages.insert(), history)
        await db.execute(
            sessions.update()
            .where(sessions.c.id == sid)
            .values(next_run_seq=201, next_msg_seq=401)
        )
    await store.enqueue("alice", sid, "还记得我叫什么")
    return await store.claim(sid)


class Broken:
    async def chat(self, request):
        raise ModelError("模拟失败")


@pytest.mark.asyncio
@pytest.mark.parametrize("failed", [False, True])
async def test_long_window(store, failed):
    run = await seed(store)
    ctx = await Context.open(store, run)
    if failed:
        store.settings.llm_provider = "deepseek"
    current = [{"role": "user", "content": run["user_input"]}]
    req = await ctx.build(current, [], Broken(), 1)
    assert estimate(req.messages, []) <= ctx.budget.available
    assert "小许" in str(req.messages)
    assert req.messages[-1] == current[0]
    assert len(await store.history("alice", run["session_id"])) == 400
    again = await Context.open(store, run)
    assert again.boundary == (0 if failed else 388)
    if not failed:
        assert "小许" in str(again.refs)
    with pytest.raises(Limit, match="CONTEXT_LIMIT"):
        await ctx.build([{"role": "user", "content": "长" * 20000}], [], Broken(), 1)


@pytest.mark.asyncio
async def test_summary_advances_only_seen_prefix(store):
    from mini_agent.llm.base import ModelResponse

    run = await seed(store)
    store.settings.llm_provider = "deepseek"
    store.settings.context_tokens = 6500
    ctx = await Context.open(store, run)

    class Summary:
        async def chat(self, request):
            assert not request.tools
            assert estimate(request.messages, []) <= ctx.budget.available
            assert request.max_output_tokens <= 600
            return ModelResponse(
                content="名字是小许",
                finish_reason="stop",
                usage={"prompt_tokens": 41, "completion_tokens": 4},
            )

    current = [{"role": "user", "content": "我叫什么"}]
    await ctx.build(current, [], Summary(), 1)
    assert 0 < ctx.boundary < 388
    assert run["model_attempts"] == 1 and run["input_tokens"] == 41
    again = await Context.open(store, run)
    assert again.summary == "名字是小许" and again.groups[0][0] == ctx.boundary + 2


@pytest.mark.asyncio
async def test_preserves_call_pair_and_original(store):
    import json

    sid = await store.create("alice")
    await store.enqueue("alice", sid, "列表")
    run = await store.claim(sid)
    ctx = await Context.open(store, run)
    content = json.dumps({"ok": True, "data": {"items": [{"title": "a" * 200}] * 100}})
    current = [
        {"role": "user", "content": "列表"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": content},
    ]
    request = await ctx.build(current, [], Broken(), 1)
    assert current[-1]["content"] == content
    assert (
        request.messages[-2]["tool_calls"][0]["id"]
        == request.messages[-1]["tool_call_id"]
    )
    assert json.loads(request.messages[-1]["content"])["truncated"]


@pytest.mark.asyncio
async def test_recall_assistant_and_correction(store):
    run = await seed(store)
    async with store.write() as db:
        for seq, txt in [
            (1, "我在甲大学"),
            (2, "我推荐的第二个项目是计算器"),
            (3, "更正，我就读于乙学院"),
        ]:
            await db.execute(
                messages.update()
                .where(
                    messages.c.session_id == run["session_id"],
                    messages.c.sequence == seq,
                )
                .values(content=txt)
            )
    run["user_input"] = "你之前推荐的第二个项目是什么"
    ctx = await Context.open(store, run)
    assert "计算器" in str(ctx.refs) and "助手" in str(ctx.refs)
    run["user_input"] = "我的学校在哪"
    ctx = await Context.open(store, run)
    assert "乙学院" in ctx.refs[-1]
