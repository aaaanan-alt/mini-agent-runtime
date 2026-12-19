from dataclasses import replace

from mini_agent.tools.base import Tool
from mini_agent.tools.calculator import Calculation, calculator
from mini_agent.tools.search import Search, search
from mini_agent.tools.todo import Todo, todo
from mini_agent.tools.weather import Weather, weather


class Registry:
    def __init__(self):
        self.tools = {}

    def register(self, name, tool):
        if name in self.tools:
            raise ValueError("工具名称重复")
        self.tools[name] = tool

    def schemas(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": t.description,
                    "parameters": t.params.model_json_schema(),
                },
            }
            for name, t in self.tools.items()
        ]


def defaults(timeout=5):
    reg = Registry()
    reg.register(
        "calculator", Tool("计算受限算术表达式，乘方用 **", Calculation, calculator)
    )
    reg.register(
        "weather", Tool("模拟天气，日期 YYYY-MM-DD，必须说明为模拟", Weather, weather)
    )
    reg.register("search", Tool("在本地模拟资料中搜索关键词", Search, search))
    reg.register(
        "todo",
        Tool(
            "当前会话待办。add 需要 title，同一任务内标题和截止时间相同的未完成新增项会复用，list 无参数，update、complete、delete 需要 id。due_at 含时区，更新时 null 清除。指代不明先询问。",
            Todo,
            todo,
            True,
        ),
    )
    reg.tools = {k: replace(v, timeout=timeout) for k, v in reg.tools.items()}
    return reg
