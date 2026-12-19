import asyncio

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import create_async_engine

from mini_agent.db.models import meta
from mini_agent.db.repositories.messages import MessageRepository
from mini_agent.db.repositories.runs import RunRepository
from mini_agent.db.repositories.sessions import SessionRepository


class Store(SessionRepository, MessageRepository, RunRepository):
    """共享连接池，每次业务写入独占一个短事务。单进程共用一个 Store。"""

    def __init__(self, settings):
        self.settings = settings
        self.admission = asyncio.Lock()
        url = URL.create(
            "mysql+asyncmy",
            username=settings.db_user,
            password=settings.db_password.get_secret_value(),
            host=settings.db_host,
            port=settings.db_port,
            database=settings.db_name,
            query={"charset": "utf8mb4"},
        )
        self.engine = create_async_engine(
            url,
            pool_pre_ping=True,
            pool_recycle=1800,
            isolation_level="READ COMMITTED",
            hide_parameters=True,
        )

    async def __aenter__(self):
        try:
            async with self.write() as db:
                await db.run_sync(meta.create_all)
        except BaseException:
            await self.engine.dispose()
            raise
        return self

    async def __aexit__(self, *args):
        await self.engine.dispose()

    def write(self):
        return self.engine.begin()

    def read(self):
        return self.engine.connect()
