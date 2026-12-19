from sqlalchemy import select

from mini_agent.db.common import now, one, uid
from mini_agent.db.models import sessions as s
from mini_agent.errors import MissingResource


async def owned(db, user, sid, lock=False):
    stmt = select(s).where(s.c.id == sid, s.c.user_id == user)
    row = await one(db, stmt.with_for_update() if lock else stmt)
    if not row:
        raise MissingResource("会话不存在或无权访问")
    return row


class SessionRepository:
    async def create(self, user, title=None):
        if not user.strip():
            raise ValueError("用户标识不能为空")
        sid = uid()
        async with self.write() as db:
            await db.execute(
                s.insert().values(
                    id=sid,
                    user_id=user,
                    title=title,
                    created_at=now(),
                    updated_at=now(),
                )
            )
        return sid

    async def owner(self, sid):
        async with self.read() as db:
            return await db.scalar(select(s.c.user_id).where(s.c.id == sid))

    async def sessions(self, user):
        async with self.read() as db:
            rows = await db.execute(
                select(s.c.id, s.c.title, s.c.updated_at)
                .where(s.c.user_id == user)
                .order_by(s.c.updated_at.desc())
            )
            return [dict(row) for row in rows.mappings()]
