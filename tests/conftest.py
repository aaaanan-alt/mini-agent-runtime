import os

import pytest_asyncio

from mini_agent.config import Settings
from mini_agent.db.database import Store
from mini_agent.db.models import meta


@pytest_asyncio.fixture
async def store():
    if os.getenv("AGENT_TEST_DB") != "mini_agent_test":
        raise RuntimeError("请使用专用测试库，设置 AGENT_TEST_DB=mini_agent_test")
    settings = Settings(_env_file=None, llm_provider="fake", db_name="mini_agent_test")
    async with Store(settings) as db:
        async with db.write() as conn:
            for table in reversed(meta.sorted_tables):
                await conn.execute(table.delete())
        yield db
