"""无网络、无共享脚本游标的规则演示客户端，仅用于本地复现。"""

import json
import re
from datetime import date, timedelta
from uuid import uuid4

from mini_agent.llm.base import ModelResponse, ToolCall


def answer(text):
    return ModelResponse(finish_reason="stop", content=text)


def call(name, **args):
    return ModelResponse(
        finish_reason="tool_calls",
        tool_calls=[
            ToolCall(
                id=str(uuid4()),
                name=name,
                arguments=json.dumps(args, ensure_ascii=False),
            )
        ],
    )


def cities(text):
    return re.findall("广州|深圳|北京|上海|杭州", text)


class DemoClient:
    async def chat(self, request):
        msgs = request.messages
        i = max(n for n, m in enumerate(msgs) if m["role"] == "user")
        q = msgs[i]["content"]
        history = "\n".join(
            m["content"] or "" for m in msgs[1:i] if m["role"] == "user"
        )
        recent = cities(history)
        if len(msgs) > i + 1:
            result = json.loads(msgs[-1]["content"])
            if not result.get("ok"):
                return answer(result.get("message", "结果已缩减，请缩小查询范围。"))
            data = result["data"]
            if "weather" in data:
                if (
                    data["weather"] == "雨"
                    and "伞" in q
                    and re.search("记录|记下|添加|提醒|待办|记得", q)
                    and not re.search(
                        "不用|不要|无需|不必|别|不下雨|没下雨|没有雨|无雨|不落雨|晴天|没雨|除非",
                        q,
                    )
                ):
                    return call("todo", action="add", title="带伞")
                return answer(
                    f"模拟天气：{data['city']} {data['date']} {data['weather']}。"
                )
            if "value" in data:
                return answer(f"计算结果为 {data['value']}。")
            if "items" in data:
                names = "、".join(x["title"] for x in data["items"]) or "暂无记录"
                return answer(
                    ("模拟搜索：" if data.get("mock") else "当前待办：") + names
                )
            prefix = (
                "模拟天气为雨，"
                if len(msgs) > i + 3
                else "周报草稿：本周完成事项待补充，下周跟进风险。"
                if "周报" in q and "写" in q
                else ""
            )
            return answer(prefix + "已记录待办：" + data["title"])
        if re.search("哪个城市|哪座城市", q):
            return answer("上次提到的是" + recent[-1] if recent else "请先说明城市。")
        weather_query = re.search(
            "天气|会不会下雨|会下雨吗|下不下雨|下雨吗|有雨吗|查.*雨", q
        )
        if weather_query or (cities(q) and "呢" in q):
            if not cities(q) and not recent:
                return answer("请说明查询的城市。")
            if not weather_query and not re.search("天气|下雨|有雨", history):
                return answer("你想了解这个城市的什么信息？")
            today = date.fromisoformat(
                re.search(r"\d{4}-\d\d-\d\d", msgs[0]["content"])[0]
            )
            dates = re.findall(r"\d{4}-\d\d-\d\d|明天|今天", q)
            if not dates:
                for msg in reversed(msgs[:i]):
                    if msg["role"] == "tool":
                        match = re.search(
                            r'"date"\s*:\s*"(\d{4}-\d\d-\d\d)"', msg["content"]
                        )
                        if match:
                            dates = [match[1]]
                            break
            day = dates[-1] if dates else "今天"
            return call(
                "weather",
                city=(cities(q) or recent)[-1],
                date=str(today + timedelta(days=int(day == "明天")))
                if day in ("今天", "明天")
                else day,
            )
        if re.search(
            "记了什么|添加了什么|查.*待办|列出|有.*待办|什么待办|让我做了什么|让你做了什么",
            q,
        ):
            return call("todo", action="list")
        if re.search("删除|完成待办|修改待办", q):
            return answer("演示模式只支持添加和列出待办。")
        if re.search("不用|不要|无需|不必|别", q):
            return answer("未修改待办。")
        if "周报" in q and "待办" in q and re.search("加|记录|记下|提醒|安排", q):
            return call("todo", action="add", title="提交周报")
        if re.search("添加|记录|记下|记待办|提醒", q):
            title = (
                "提交周报"
                if "周报" in q
                else re.sub("帮我|添加|一个|待办|记录|记下|提醒|事项", "", q).strip(
                    " ：。"
                )
            )
            return call("todo", action="add", title=title)
        if "搜索" in q:
            return call("search", query=q.split("搜索")[-1].strip())
        expr = re.search(r"[\d.()]+(?:\s*[-+*/×÷]\s*[\d.()]+)+", q)
        if expr:
            return call("calculator", expression=expr[0])
        if re.search("叫什么|名字|还记得", q):
            names = re.findall(
                r"(?:我叫|改名为|叫我)([\u4e00-\u9fffA-Za-z]{1,12})", history
            )
            return answer("你叫" + names[-1] if names else "这个窗口里还没有你的名字。")
        return answer("已收到：" + q[:150] + "（本地规则演示）")
