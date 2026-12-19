import json
from time import monotonic

from sqlalchemy import func, select

from mini_agent.db.common import now, uid
from mini_agent.db.models import runs, steps


async def event(db, rid, name, status="ok", *, start=None, call_id=None, **metrics):
    # 同一 Run 的所有事件写入先取行锁，序号与业务变更共用事务。
    await db.scalar(select(runs.c.id).where(runs.c.id == rid).with_for_update())
    index = await db.scalar(
        select(func.max(steps.c.step_index)).where(steps.c.run_id == rid)
    )
    await db.execute(
        steps.insert().values(
            id=uid(),
            run_id=rid,
            step_index=(index or 0) + 1,
            event_type=name,
            status=status,
            tool_call_id=call_id,
            metadata=json.dumps(metrics),
            duration_ms=None if start is None else round((monotonic() - start) * 1000),
            created_at=now(),
        )
    )


async def trace(store, run, *args, **kwargs):
    async with store.write() as db:
        await event(db, run["id"], *args, **kwargs)
