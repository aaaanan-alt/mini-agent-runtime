"""离线演示。运行 python -m mini_agent.demo，无需 API Key。"""

import asyncio
import json

from sqlalchemy import select

from mini_agent.agent.runtime import Runtime
from mini_agent.config import Settings
from mini_agent.db.database import Store
from mini_agent.db.models import runs
from mini_agent.llm.base import ModelResponse, ToolCall
from mini_agent.llm.fake import FakeLLMClient
from mini_agent.scheduler import Scheduler


def request_tool(name, key, **args):
    call = ToolCall(id=key, name=name, arguments=json.dumps(args, ensure_ascii=False))
    return ModelResponse(finish_reason="tool_calls", tool_calls=[call])


async def main():
    client = FakeLLMClient(
        [
            request_tool("weather", "c1", city="广州", date="2026-12-20"),
            request_tool("todo", "c2", action="add", title="带伞"),
            ModelResponse(finish_reason="stop", content="模拟天气为雨，已记录带伞。"),
            request_tool("todo", "c3", action="list"),
            ModelResponse(finish_reason="stop", content="你的待办是带伞。"),
        ]
    )
    async with Store(Settings(llm_provider="fake")) as db:
        # 演示的脚本只适用于本次新建会话，不能接管其他业务的排队任务。
        async with db.read() as conn:
            if await conn.scalar(
                select(runs.c.id)
                .where(runs.c.status.in_(["RUNNING", "QUEUED"]))
                .limit(1)
            ):
                raise RuntimeError("数据库中仍有未完成任务，请使用独立的空闲演示库")
        sid = await db.create("小许")
        async with Scheduler(Runtime(db, client)) as queue:
            first = await queue.submit("小许", sid, "2026-12-20 广州如果下雨就记下带伞")
            second = await queue.submit("小许", sid, "我记了什么？")
            await queue.idle()
        for rid in (first, second):
            run = await db.get("小许", rid)
            print(
                "任务",
                run["sequence"],
                run["status"],
                "模型轮次",
                run["model_rounds"],
                "工具次数",
                run["tool_call_count"],
                run["error_code"] or "",
            )
        for msg in await db.history("小许", sid):
            print(
                msg["role"],
                msg.get("tool_call_id", ""),
                msg.get("tool_calls") or msg["content"],
            )


if __name__ == "__main__":
    asyncio.run(main())
