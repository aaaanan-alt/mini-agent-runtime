import json

from sqlalchemy import select

from mini_agent.db.common import now, uid
from mini_agent.db.models import messages as m
from mini_agent.db.models import runs as r
from mini_agent.db.models import sessions as s
from mini_agent.db.repositories.sessions import owned


async def append(db, run, msg):
    sid = run["session_id"]
    seq = await db.scalar(
        select(s.c.next_msg_seq).where(s.c.id == sid).with_for_update()
    )
    await db.execute(
        s.update().where(s.c.id == sid).values(next_msg_seq=seq + 1, updated_at=now())
    )
    await db.execute(
        m.insert().values(
            id=uid(),
            session_id=sid,
            run_id=run["id"],
            sequence=seq,
            created_at=now(),
            role=msg["role"],
            content=msg.get("content"),
            tool_calls=json.dumps(msg["tool_calls"]) if msg.get("tool_calls") else None,
            tool_call_id=msg.get("tool_call_id"),
        )
    )


class MessageRepository:
    async def history(self, user, sid):
        async with self.read() as db:
            await owned(db, user, sid)
            rows = await db.execute(
                select(m)
                .join(r, m.c.run_id == r.c.id)
                .where(m.c.session_id == sid, r.c.status == "COMPLETED")
                .order_by(m.c.sequence)
            )
            return [message_dict(row) for row in rows.mappings()]


def message_dict(row):
    msg = {"role": row["role"], "content": row["content"]}
    if row["tool_calls"]:
        msg["tool_calls"] = json.loads(row["tool_calls"])
    if row["tool_call_id"]:
        msg["tool_call_id"] = row["tool_call_id"]
    return msg
