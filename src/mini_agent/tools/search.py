from pydantic import Field

from mini_agent.tools.base import Args


class Search(Args):
    query: str = Field(min_length=1, max_length=100)


async def search(args):
    entries = [
        ("广州出行", "雨天携带雨伞。"),
        ("周报模板", "本周进展、风险和下周计划。"),
        ("Agent Loop", "模型决策后执行工具并回填结果。"),
    ]
    return {
        "mock": True,
        "items": [
            {"title": t, "summary": s, "source": "本地示例库"}
            for t, s in entries
            if args.query.casefold() in (t + s).casefold()
        ],
    }
