"""显式开启的真实模型冒烟测试。只在新会话运行，预算按一次进程累计。"""

import asyncio
import sys

from sqlalchemy import select

from mini_agent.agent.budget import estimate
from mini_agent.agent.runtime import Runtime
from mini_agent.config import Settings
from mini_agent.db.database import Store
from mini_agent.db.models import executions
from mini_agent.errors import ModelError
from mini_agent.llm.deepseek import DeepSeekClient


class Meter:
    def __init__(self, client):
        self.client = client
        self.calls = self.inputs = self.outputs = 0
        self.stopped = False

    async def chat(self, request):
        n = estimate(request.messages, request.tools)
        if (
            self.stopped
            or self.calls >= 16
            or self.inputs + n > 32000
            or self.outputs + request.max_output_tokens > 8000
        ):
            self.stopped = True
            raise ModelError("联调预算不足")
        self.calls += 1
        self.inputs += n
        self.outputs += request.max_output_tokens
        print(
            "累计请求、估算输入、预留输出",
            self.calls,
            self.inputs,
            self.outputs,
            flush=True,
        )
        try:
            return await self.client.chat(request)
        except ModelError as exc:
            print("请求失败", type(exc).__name__)
            raise


async def main(calculator_only=False):
    cfg = Settings(llm_provider="deepseek", output_tokens=500, llm_max_retries=1)
    async with Store(cfg) as db, DeepSeekClient(cfg) as client:
        client.client._client.follow_redirects = False
        meter = Meter(client)
        runtime = Runtime(db, meter)
        user = "synthetic-check"
        a, b = await db.create(user), await db.create(user)
        cases = [
            (a, "请只回复你好", "你好", []),
            (a, "必须使用 calculator 计算 128*36，回答纯数字", "4608", ["calculator"]),
            (
                a,
                "查广州明天的天气，如果有雨就用 todo 添加待办带伞，说明结果",
                "伞",
                ["weather", "todo"],
            ),
            (a, "刚才记录了什么？调用 todo 查询后回答", "伞", ["todo"]),
            (b, "查深圳今天的天气，只有下雨才添加带伞待办", "晴", ["weather"]),
        ]
        ok = True
        if calculator_only:
            cases = cases[1:2]
        for i, (sid, q, word, expected) in enumerate(cases, 1):
            rid = await db.enqueue(user, sid, q)
            await runtime.process(await db.claim(sid))
            row = await db.get(user, rid)
            async with db.read() as conn:
                names = list(
                    await conn.scalars(
                        select(executions.c.tool_name)
                        .where(
                            executions.c.run_id == rid,
                            executions.c.status == "succeeded",
                        )
                        .order_by(executions.c.call_index)
                    )
                )
            passed = names == expected and word in (row["final_answer"] or "").replace(
                ",", ""
            )
            print(
                i,
                row["status"],
                row["error_code"],
                row["input_tokens"],
                row["output_tokens"],
                passed,
            )
            ok &= passed
            if meter.stopped or row["status"] != "COMPLETED":
                break
        return ok and not meter.stopped


if __name__ == "__main__":
    if sys.argv[1:] not in (["--live"], ["--live", "--calculator"]):
        sys.exit("需要 --live，此操作会产生费用")
    try:
        sys.exit(0 if asyncio.run(main("--calculator" in sys.argv)) else 1)
    except Exception as exc:
        sys.exit("联调失败：" + type(exc).__name__)
