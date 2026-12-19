from datetime import date

from pydantic import Field

from mini_agent.errors import ToolError
from mini_agent.tools.base import Args


class Weather(Args):
    city: str = Field(min_length=1, max_length=40)
    date: str


async def weather(args):
    forecast = {"广州": "雨", "深圳": "晴", "北京": "晴", "上海": "雨", "杭州": "阴"}
    if args.city not in forecast:
        raise ToolError("模拟数据中没有该城市，请询问用户")
    try:
        day = date.fromisoformat(args.date)
    except ValueError:
        raise ToolError("请使用有效日期 YYYY-MM-DD") from None
    return {
        "mock": True,
        "source": "本地模拟天气",
        "city": args.city,
        "date": day.isoformat(),
        "weather": forecast[args.city],
    }
