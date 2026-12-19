from datetime import timedelta

from sqlalchemy import case, func, select

from mini_agent.db.common import digest, now, one, uid
from mini_agent.db.models import runs as r
from mini_agent.db.models import sessions as s
from mini_agent.db.repositories.messages import append
from mini_agent.db.repositories.sessions import owned
from mini_agent.errors import KeyConflict, MissingResource, QueueFull
from mini_agent.trace import event


async def expire(db, ttl, sid=None):
    stmt = select(r.c.id).where(
        r.c.status == "QUEUED", r.c.created_at <= now() - timedelta(seconds=ttl)
    )
    if sid:
        stmt = stmt.where(r.c.session_id == sid)
    for rid in (await db.scalars(stmt.with_for_update())).all():
        await db.execute(
            r.update()
            .where(r.c.id == rid)
            .values(status="EXPIRED", finished_at=now(), error_code="QUEUE_TIMEOUT")
        )
        await event(db, rid, "RUN_EXPIRED", "error", error_code="QUEUE_TIMEOUT")


async def lock_session(db, sid):
    await db.scalar(select(s.c.id).where(s.c.id == sid).with_for_update())


class RunRepository:
    async def get(self, user, rid):
        async with self.read() as db:
            row = await one(
                db, select(r).join(s).where(r.c.id == rid, s.c.user_id == user)
            )
            if not row:
                raise MissingResource("任务不存在或无权访问")
            row.pop("active_session")
            return row

    async def enqueue(self, user, sid, text, key=None):
        if not text.strip():
            raise ValueError("消息不能为空")
        async with self.admission, self.write() as db:
            session = await owned(db, user, sid, lock=True)
            if key is not None:
                old = await one(
                    db,
                    select(r.c.id, r.c.input_hash).where(
                        r.c.session_id == sid, r.c.request_key == key
                    ),
                )
                if old:
                    if old["input_hash"] != digest(text):
                        raise KeyConflict("相同请求键对应不同内容")
                    return old["id"]
            total, local = (
                await db.execute(
                    select(
                        func.count(), func.count(case((r.c.session_id == sid, 1)))
                    ).where(r.c.status == "QUEUED")
                )
            ).one()
            if (
                total >= self.settings.global_queue_limit
                or (local or 0) >= self.settings.session_queue_limit
            ):
                raise QueueFull("等待队列已满，请稍后再试")
            seq = session["next_run_seq"]
            rid = uid()
            await db.execute(
                s.update()
                .where(s.c.id == sid)
                .values(next_run_seq=seq + 1, updated_at=now())
            )
            await db.execute(
                r.insert().values(
                    id=rid,
                    session_id=sid,
                    sequence=seq,
                    user_input=text,
                    request_key=key,
                    input_hash=digest(text),
                    status="QUEUED",
                    created_at=now(),
                )
            )
            await event(db, rid, "RUN_QUEUED")
            return rid

    async def pending(self, restart=False, ttl=300):
        async with self.write() as db:
            if restart:
                for rid in (
                    await db.scalars(
                        select(r.c.id).where(r.c.status == "RUNNING").with_for_update()
                    )
                ).all():
                    await event(
                        db, rid, "RUN_INTERRUPTED", "error", error_code="RESTART"
                    )
                await db.execute(
                    r.update()
                    .where(r.c.status == "RUNNING")
                    .values(
                        status="INTERRUPTED",
                        phase=None,
                        finished_at=now(),
                        error_code="RESTART",
                    )
                )
            await expire(db, ttl)
            return (
                await db.execute(
                    select(r.c.session_id, r.c.id)
                    .where(r.c.status == "QUEUED")
                    .order_by(r.c.created_at, r.c.sequence)
                )
            ).all()

    async def claim(self, sid, ttl=300):
        async with self.write() as db:
            await lock_session(db, sid)
            if await db.scalar(select(r.c.id).where(r.c.active_session == sid)):
                return None
            await expire(db, ttl, sid)
            row = await one(
                db,
                select(r)
                .where(r.c.session_id == sid, r.c.status == "QUEUED")
                .order_by(r.c.sequence)
                .limit(1)
                .with_for_update(),
            )
            if not row:
                return None
            fields = dict(status="RUNNING", phase="load", started_at=now())
            result = await db.execute(
                r.update()
                .where(r.c.id == row["id"], r.c.status == "QUEUED")
                .values(**fields)
            )
            if not result.rowcount:
                return None
            row.update(fields)
            row.pop("active_session")
            await event(db, row["id"], "RUN_STARTED")
            await append(db, row, {"role": "user", "content": row["user_input"]})
            return row

    async def update(
        self, run, phase=None, status="RUNNING", answer=None, error=None, message=None
    ):
        if status not in {
            "RUNNING",
            "FAILED",
            "INTERRUPTED",
            "COMPLETED",
            "LIMIT_REACHED",
        } or (status == "COMPLETED") != (answer is not None):
            raise ValueError("非法任务状态或回答")
        counts = {
            k: run[k]
            for k in (
                "model_rounds",
                "model_attempts",
                "tool_call_count",
                "input_tokens",
                "output_tokens",
                "usage_known",
            )
        }
        async with self.write() as db:
            await lock_session(db, run["session_id"])
            result = await db.execute(
                r.update()
                .where(
                    r.c.id == run["id"],
                    r.c.session_id == run["session_id"],
                    r.c.status == "RUNNING",
                )
                .values(
                    status=status,
                    phase=phase if status == "RUNNING" else None,
                    finished_at=None if status == "RUNNING" else now(),
                    final_answer=answer,
                    error_code=error,
                    **counts,
                )
            )
            if not result.rowcount:
                return False
            if answer is not None:
                message = {"role": "assistant", "content": answer}
            if message:
                await append(db, run, message)
            if status != "RUNNING":
                await event(
                    db,
                    run["id"],
                    "RUN_" + status,
                    "ok" if status == "COMPLETED" else "error",
                    error_code=error,
                    **counts,
                )
            return True
