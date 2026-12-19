import json
from datetime import UTC

from sqlalchemy import select

from mini_agent.db.common import now, one, uid
from mini_agent.db.models import executions as e
from mini_agent.db.models import runs as r
from mini_agent.db.models import todos as t
from mini_agent.db.repositories.runs import lock_session


async def lookup(db, rid, cid):
    return await one(db, select(e).where(e.c.run_id == rid, e.c.tool_call_id == cid))


async def prior_add(db, run, title, due_at):
    # 持有会话行锁时调用。仅复用本任务已创建且仍存在的相同待办。
    results = await db.scalars(
        select(e.c.result)
        .where(
            e.c.run_id == run["id"], e.c.tool_name == "todo", e.c.status == "succeeded"
        )
        .order_by(e.c.call_index.desc())
    )
    for payload in results:
        data = json.loads(payload)["data"]
        if data.get("created_by_action") != "add":
            continue
        row = await one(
            db,
            select(t.c.id, t.c.title, t.c.status, t.c.due_at, t.c.completed_at).where(
                t.c.id == data["id"],
                t.c.session_id == run["session_id"],
                t.c.title == title,
                t.c.due_at == due_at,
                t.c.status == "open",
            ),
        )
        if row:
            return public(row)
    return None


async def guard(db, run):
    sid = run["session_id"]
    await lock_session(db, sid)
    if not await db.scalar(
        select(r.c.id)
        .where(r.c.id == run["id"], r.c.session_id == sid, r.c.status == "RUNNING")
        .with_for_update()
    ):
        raise RuntimeError("任务不在运行中")


async def record(db, run, call, hashed, result, content):
    await db.execute(
        e.insert().values(
            id=uid(),
            run_id=run["id"],
            tool_call_id=call.id,
            call_index=run["tool_call_count"],
            tool_name=call.name,
            arguments_hash=hashed,
            status="succeeded" if result["ok"] else "failed",
            result=content,
            error_code=result.get("error_code"),
            created_at=now(),
        )
    )


def public(row):
    return {
        k: v.replace(tzinfo=UTC).isoformat() if k.endswith("_at") and v else v
        for k, v in row.items()
    }


async def change_todo(db, sid, args, due):
    cols = select(t.c.id, t.c.title, t.c.status, t.c.due_at, t.c.completed_at).where(
        t.c.session_id == sid
    )
    if args.action == "list":
        rows = await db.execute(cols.order_by(t.c.created_at, t.c.id))
        return {"items": [public(row) for row in rows.mappings()]}
    tid = args.id
    if args.action == "add":
        tid = uid()
        await db.execute(
            t.insert().values(
                id=tid,
                session_id=sid,
                title=args.title,
                due_at=due,
                created_at=now(),
                updated_at=now(),
            )
        )
    else:
        target = (t.c.id == tid) & (t.c.session_id == sid)
        old = await one(db, cols.where(target).with_for_update())
        if not old:
            return None
        if args.action == "delete":
            await db.execute(t.delete().where(target))
            return {"deleted": tid}
        if args.action == "complete":
            values = dict(status="completed", completed_at=old["completed_at"] or now())
        else:
            values = dict(
                title=args.title or old["title"],
                due_at=due if "due_at" in args.model_fields_set else old["due_at"],
            )
        await db.execute(t.update().where(target).values(updated_at=now(), **values))
    return public(await one(db, cols.where(t.c.id == tid)))
