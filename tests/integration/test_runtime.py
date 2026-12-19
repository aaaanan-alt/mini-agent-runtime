import asyncio
import json

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from mini_agent.agent.limits import Limits
from mini_agent.agent.runtime import Runtime
from mini_agent.db.database import Store
from mini_agent.db.models import sessions, todos
from mini_agent.errors import ModelError, TransientModelError
from mini_agent.llm.base import ModelResponse, ToolCall
from mini_agent.llm.fake import FakeLLMClient
from mini_agent.scheduler import Scheduler
from mini_agent.tools import Calculation, Tool, defaults, execute

pytestmark = pytest.mark.asyncio


def answer(text="完成"):
    return ModelResponse(
        content=text,
        finish_reason="stop",
        usage={"prompt_tokens": 3, "completion_tokens": 2},
    )


def call(name="calculator", key="c1", **args):
    return ToolCall(id=key, name=name, arguments=json.dumps(args, ensure_ascii=False))


def ask(*calls):
    return ModelResponse(finish_reason="tool_calls", tool_calls=list(calls))


async def drive(store, script, **kwargs):
    sid = await store.create("甲")
    client = FakeLLMClient(script)
    async with Scheduler(Runtime(store, client, **kwargs)) as queue:
        rid = await queue.submit("甲", sid, "你好")
        await queue.idle()
    return await store.get("甲", rid), client


async def test_end(store):
    r, c = await drive(store, [answer()])
    assert (r["status"], r["phase"], r["model_rounds"], r["output_tokens"]) == (
        "COMPLETED",
        None,
        1,
        2,
    )
    assert not await store.claim(r["session_id"])
    assert not await store.update(r, status="FAILED")
    assert len(c.requests) == 1


async def test_retry(store):
    delays = []

    async def sleep(t):
        delays.append(t)

    e = TransientModelError("临时异常")
    r, c = await drive(store, [e, e, answer()], sleep=sleep)
    assert (
        len(delays) == 2
        and 1 <= delays[0] <= 1.25
        and 2 <= delays[1] <= 2.25
        and r["model_attempts"] == 3
        and r["model_rounds"] == 1
    )
    assert r["status"] == "COMPLETED" and not r["usage_known"]
    r, c = await drive(store, [e] * 4, sleep=sleep)
    assert r["status"] == "FAILED" and len(c.requests) == 3
    r, c = await drive(store, [ModelError("认证失败"), answer()], sleep=sleep)
    assert r["status"] == "FAILED" and len(c.requests) == 1


async def test_two_decisions(store):
    r, c = await drive(
        store,
        [
            ask(call("weather", city="广州", date="2026-12-20")),
            ask(
                call("todo", "c2", action="add", title="带伞"),
                call("todo", "c3", action="list"),
            ),
            answer(),
        ],
    )
    assert (r["model_rounds"], r["tool_call_count"], r["status"]) == (3, 3, "COMPLETED")
    assert "雨" in c.requests[1].messages[-1]["content"]
    msgs = c.requests[2].messages
    assert [m["tool_call_id"] for m in msgs[-2:]] == ["c2", "c3"]
    assert json.loads(msgs[-1]["content"])["data"]["items"][0]["title"] == "带伞"
    assert msgs[-3]["tool_calls"][0]["id"] == "c2"
    assert len(c.requests[0].tools) == 4
    assert (await store.history("甲", r["session_id"]))[:-1] == msgs[1:]


@pytest.mark.parametrize(
    "limits,code,count",
    [
        (Limits(rounds=1), "ROUND_LIMIT", 1),
        (Limits(calls=0), "TOOL_LIMIT", 0),
        (Limits(), "NO_PROGRESS", 3),
    ],
)
async def test_limits(store, limits, code, count):
    r, _ = await drive(
        store,
        [ask(call(key=str(i), expression="2+3")) for i in range(4)],
        limits=limits,
    )
    assert (r["status"], r["error_code"], r["tool_call_count"]) == (
        "LIMIT_REACHED",
        code,
        count,
    )
    assert not await store.history("甲", r["session_id"])


async def test_timeout(store):
    async def slow(t):
        await asyncio.sleep(5)

    r, _ = await drive(
        store, [TransientModelError()], sleep=slow, limits=Limits(seconds=0.1)
    )
    assert r["error_code"] == "RUN_TIMEOUT"


@pytest.mark.parametrize(
    "expr",
    ["1/0", "2**100", "a.b", "print(1)", "True", "9" * 150, "1e500", "[1]", "1+"],
)
async def test_invalid_math(store, expr):
    _, c = await drive(store, [ask(call(expression=expr)), answer()])
    assert not json.loads(c.requests[1].messages[-1]["content"])["ok"]


async def test_tools(store):
    reg = defaults()
    with pytest.raises(ValueError):
        reg.register("todo", reg.tools["todo"])

    async def slow(a):
        await asyncio.sleep(2)

    reg.register("slow", Tool("慢工具", Calculation, slow, timeout=0.01))
    bad = call(key="bad")
    bad.arguments = "{"
    _, c = await drive(
        store,
        [
            ask(
                call(expression="128 × 36"),
                call("weather", "2", city="深圳", date="2026-12-19"),
                call("search", "3", query="周报"),
                call("search", "4", query="不存在"),
                call("x", "5"),
                bad,
                call("todo", "6", action="list", session_id="fake"),
                call("slow", "7", expression="2"),
                call("weather", "8", city="未知", date="2026-12-19"),
            ),
            answer(),
        ],
        registry=reg,
    )
    items = [
        json.loads(m["content"]) for m in c.requests[1].messages if m["role"] == "tool"
    ]
    assert items[0]["data"]["value"] == 4608 and items[1]["data"]["weather"] == "晴"
    assert (
        items[2]["data"]["mock"]
        and items[2]["data"]["items"]
        and not items[3]["data"]["items"]
    )
    assert [x["error_code"] for x in items[4:]] == [
        "UNKNOWN_TOOL",
        "INVALID_ARGS",
        "INVALID_ARGS",
        "TOOL_TIMEOUT",
        "TOOL_ERROR",
    ]


async def active(store, user, sid):
    await store.enqueue(user, sid, "测试")
    return await store.claim(sid)


async def invoke(store, run, key, **args):
    run["tool_call_count"] += 1
    msg = await execute(store, defaults(), run, call("todo", key, **args))
    return json.loads(msg["content"])


async def test_isolation_and_crud(store):
    a, b, c = [await store.create(u) for u in ("甲", "甲", "乙")]
    ra = await active(store, "甲", a)
    item = (
        await invoke(
            store,
            ra,
            "1",
            action="add",
            title="周报",
            due_at="2026-12-20T10:00:00+08:00",
        )
    )["data"]
    tid = item["id"]
    assert "02:00" in item["due_at"]
    for sid, user in [(b, "甲"), (c, "乙")]:
        other = await active(store, user, sid)
        assert not (await invoke(store, other, "1", action="delete", id=tid))["ok"]
        assert not (await invoke(store, other, "2", action="list"))["data"]["items"]
    assert len(await store.sessions("甲")) == 2
    for operation in (
        store.get("乙", ra["id"]),
        store.history("乙", a),
        store.enqueue("乙", a, "偷看"),
    ):
        with pytest.raises(LookupError):
            await operation
    updated = await invoke(
        store, ra, "2", action="update", id=tid, title="提交周报", due_at=None
    )
    assert updated["data"]["title"] == "提交周报" and updated["data"]["due_at"] is None
    assert (await invoke(store, ra, "3", action="complete", id=tid))["data"][
        "completed_at"
    ]
    assert not (await invoke(store, ra, "4", action="delete"))["ok"]
    assert (await invoke(store, ra, "5", action="delete", id=tid))["ok"]
    assert not (await invoke(store, ra, "6", action="list"))["data"]["items"]


async def test_atomic(store, monkeypatch):
    sid = await store.create("甲")
    r = await active(store, "甲", sid)

    async def fail(*args):
        raise RuntimeError("模拟工具记录写入失败")

    with monkeypatch.context() as patch:
        patch.setattr("mini_agent.tools.executor.record", fail)
        with pytest.raises(RuntimeError, match="模拟"):
            await invoke(store, r, "1", action="add", title="回滚")
    async with store.read() as db:
        assert not await db.scalar(select(todos.c.id))
    with pytest.raises(IntegrityError):
        async with store.write() as db:
            await db.execute(sessions.delete().where(sessions.c.id == sid))
    first = await invoke(store, r, "a", action="add", title="只写一次")
    assert first == await invoke(store, r, "a", title="只写一次", action="add")
    with pytest.raises(ValueError):
        await invoke(store, r, "a", action="add", title="冲突")
    assert len((await invoke(store, r, "b", action="list"))["data"]["items"]) == 1


async def test_reopen(store):
    path = store.settings
    async with Store(path) as db:
        sid = await db.create("甲")
        await Runtime(db, FakeLLMClient([answer("旧回答")])).process(
            await active(db, "甲", sid)
        )
        r = await active(db, "甲", sid)
        await invoke(db, r, "1", action="add", title="带伞")
        pending = await db.enqueue("甲", sid, "追问")
    async with Store(path) as db:
        client = FakeLLMClient([ask(call("todo", action="list")), answer()])
        async with Scheduler(Runtime(db, client)) as queue:
            await queue.idle()
        assert (await db.get("甲", r["id"]))["status"] == "INTERRUPTED"
        assert (await db.get("甲", pending))["status"] == "COMPLETED"
        assert [m["content"] for m in client.requests[0].messages[1:]] == [
            "测试",
            "旧回答",
            "追问",
        ]
        assert client.requests[1].messages[-1]["content"].count("带伞") == 1


async def test_queue(store):
    s = await store.create("甲")
    rid = await store.enqueue("甲", s, "相同", "k")
    assert rid == await store.enqueue("甲", s, "相同", "k")
    with pytest.raises(ValueError):
        await store.enqueue("甲", s, "不同", "k")
    for i in range(9):
        await store.enqueue("甲", s, str(i))
    with pytest.raises(OverflowError):
        await store.enqueue("甲", s, "满")
    assert not await store.pending(ttl=0)
    assert (await store.get("甲", rid))["status"] == "EXPIRED"


async def test_fifo(store):
    a, b, c = [await store.create("甲") for _ in range(3)]
    release = asyncio.Event()
    both = asyncio.Event()
    seen = {}

    class Client:
        async def chat(self, request):
            text = request.messages[-1]["content"]
            seen[text] = [m["content"] for m in request.messages[1:]]
            if len(seen) == 2:
                both.set()
            await release.wait()
            return answer(text + "答")

    async with Scheduler(Runtime(store, Client()), parallel=2, interval=0.02) as q:
        try:
            for sid, text in [(a, "一"), (a, "二"), (b, "三"), (c, "四")]:
                await q.submit("甲", sid, text)
            await asyncio.wait_for(both.wait(), 3)
            assert seen == {"一": ["一"], "三": ["三"]}
        finally:
            release.set()
        await q.idle()
        assert seen["二"] == ["一", "一答", "二"] and seen["四"] == ["四"]
        assert not q.workers
        lost = await store.enqueue("甲", a, "漏通知")
        async with asyncio.timeout(3):
            while (await store.get("甲", lost))["status"] != "COMPLETED":
                await asyncio.sleep(0.01)
        await q.idle()
        assert not q.workers


async def test_continue(store):
    sid = await store.create("甲")
    client = FakeLLMClient([ModelError("错误"), answer()])
    async with Scheduler(Runtime(store, client)) as q:
        first = await q.submit("甲", sid, "失败")
        second = await q.submit("甲", sid, "下一条")
        await q.idle()
    assert (await store.get("甲", first))["status"] == "FAILED"
    assert (await store.get("甲", second))["status"] == "COMPLETED"
    assert len(client.requests[1].messages) == 2


async def test_recycle_race(store, monkeypatch):
    sid = await store.create("甲")
    retiring = asyncio.Event()
    release = asyncio.Event()
    claim = store.claim

    async def pause(*args):
        row = await claim(*args)
        if row is None and not retiring.is_set():
            retiring.set()
            await release.wait()
        return row

    monkeypatch.setattr(store, "claim", pause)
    client = FakeLLMClient([answer("一"), answer("二")])
    async with Scheduler(Runtime(store, client)) as q:
        await q.submit("甲", sid, "第一条")
        await asyncio.wait_for(retiring.wait(), 3)
        next_run = asyncio.create_task(q.submit("甲", sid, "第二条"))
        await asyncio.sleep(0)
        release.set()
        rid = await next_run
        await q.idle()
        assert not q.workers
        assert len(client.requests) == 2
        assert (await store.get("甲", rid))["final_answer"] == "二"


async def test_cancel(store):
    entered = asyncio.Event()

    class Slow:
        async def chat(self, request):
            entered.set()
            await asyncio.Event().wait()

    sid = await store.create("甲")
    r = await active(store, "甲", sid)
    task = asyncio.create_task(Runtime(store, Slow()).process(r))
    await asyncio.wait_for(entered.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    row = await store.get("甲", r["id"])
    assert row["status"] == "INTERRUPTED" and not row["usage_known"]


async def test_global_limit(store):
    for _ in range(10):
        sid = await store.create("甲")
        for i in range(10):
            await store.enqueue("甲", sid, str(i))
    extra = await store.create("甲")
    with pytest.raises(OverflowError):
        await store.enqueue("甲", extra, "超限")


async def test_per_attempt_timeout(store):
    class Slow:
        async def chat(self, request):
            await asyncio.sleep(1)

    sid = await store.create("甲")
    r = await active(store, "甲", sid)
    await Runtime(
        store,
        Slow(),
        limits=Limits(request_seconds=0.01),
        sleep=lambda _: asyncio.sleep(0),
    ).process(r)
    row = await store.get("甲", r["id"])
    assert row["status"] == "FAILED" and row["model_attempts"] == 3


async def test_mysql_concurrent_claim_and_unique_guard(store):
    from mini_agent.db.models import runs

    sid = await store.create("甲")
    first = await store.enqueue("甲", sid, "第一条")
    second = await store.enqueue("甲", sid, "第二条")
    rows = await asyncio.gather(store.claim(sid), store.claim(sid))
    assert [r["id"] for r in rows if r] == [first]
    with pytest.raises(IntegrityError):
        async with store.write() as db:
            await db.execute(
                runs.update().where(runs.c.id == second).values(status="RUNNING")
            )
    await store.update(next(r for r in rows if r), status="FAILED")
    assert (await store.claim(sid))["id"] == second


async def test_cached_tool_skips_handler(store):
    sid = await store.create("甲")
    r = await active(store, "甲", sid)
    reg = defaults()
    seen = []

    async def echo(a):
        seen.append(a.expression)
        return {"value": a.expression}

    reg.register("echo", Tool("回显", Calculation, echo))
    for i in [1, 2]:
        r["tool_call_count"] = i
        await execute(store, reg, r, call("echo", expression="123"))
    assert seen == ["123"]


async def test_configured_retries_and_deadline(store):
    err = TransientModelError("限流", retry_after=15)
    r, c = await drive(store, [err, answer()], limits=Limits(seconds=5))
    assert r["error_code"] == "RUN_TIMEOUT" and len(c.requests) == 1
    r, c = await drive(store, [err, answer()], limits=Limits(retries=0))
    assert r["status"] == "FAILED" and len(c.requests) == 1
    seen = []

    async def sleep(t):
        seen.append(t)

    r, c = await drive(store, [err, answer()], sleep=sleep)
    assert seen == [15] and r["model_attempts"] == 2


async def test_concurrent_admission(store):
    store.settings.global_queue_limit = 2
    a, b = await store.create("甲"), await store.create("乙")
    ids = await asyncio.gather(
        *(store.enqueue("甲", a, "相同", "key") for _ in range(5))
    )
    assert len(set(ids)) == 1
    result = await asyncio.gather(
        store.enqueue("甲", a, "第二条"),
        store.enqueue("乙", b, "另一窗口"),
        return_exceptions=True,
    )
    assert sum(isinstance(v, OverflowError) for v in result) == 1


async def test_stale_run_never_calls_model(store):
    sid = await store.create("甲")
    run = await active(store, "甲", sid)
    await store.update(run, status="INTERRUPTED")
    client = FakeLLMClient([answer()])
    await Runtime(store, client).process(run)
    assert not client.requests
    assert (await store.get("甲", run["id"]))["status"] == "INTERRUPTED"


async def test_shutdown_waits_for_accepted_submission(store, monkeypatch):
    sid = await store.create("甲")
    enter, release = asyncio.Event(), asyncio.Event()
    enqueue = store.enqueue

    async def paused(*args):
        enter.set()
        await release.wait()
        return await enqueue(*args)

    monkeypatch.setattr(store, "enqueue", paused)
    q = await Scheduler(Runtime(store, FakeLLMClient([]))).__aenter__()
    pending = asyncio.create_task(q.submit("甲", sid, "已接收"))
    await asyncio.wait_for(enter.wait(), 3)
    closing = asyncio.create_task(q.__aexit__(None, None, None))
    await asyncio.sleep(0)
    release.set()
    await closing
    rid = await pending
    assert (await store.get("甲", rid))["status"] == "QUEUED"
    with pytest.raises(RuntimeError):
        await q.submit("甲", sid, "已关停")
    async with Scheduler(Runtime(store, FakeLLMClient([answer()]))) as restarted:
        await restarted.idle()
    assert (await store.get("甲", rid))["status"] == "COMPLETED"


async def test_todo_duplicate_intent(store):
    a = call(
        "todo", "a", action="add", title="带伞", due_at="2027-01-01T08:00:00+08:00"
    )
    b = call("todo", "b", action="add", title=" 带伞 ", due_at="2027-01-01T00:00:00Z")
    c = call("todo", "c", action="add", title="带伞")
    row, client = await drive(store, [ask(a), ask(b, c), answer()])
    results = [
        json.loads(m["content"])["data"]
        for m in client.requests[-1].messages
        if m["role"] == "tool"
    ]
    assert results[0]["id"] == results[1]["id"] != results[2]["id"]
    assert results[1]["reused"]
    run = await active(store, "甲", row["session_id"])
    run["tool_call_count"] = 1
    await execute(store, defaults(), run, c)
    async with store.read() as db:
        assert len(list(await db.scalars(select(todos.c.id)))) == 3
