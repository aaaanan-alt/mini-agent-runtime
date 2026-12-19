"""通过本机 HTTP 服务验证两个独立窗口，无第三方依赖。"""

import json
import time
from urllib.request import Request, urlopen
from uuid import uuid4


def api(path, data=None):
    req = Request(
        "http://127.0.0.1:8000" + path,
        data=None if data is None else json.dumps(data).encode(),
        headers={"Content-Type": "application/json", **AUTH},
    )
    with urlopen(req, timeout=5) as r:
        return json.load(r)


AUTH = {}


def ask(window, text, expected):
    rid = api("/sessions/" + window + "/runs", {"message": text})["run_id"]
    path = "/runs/" + rid
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        row = api(path)
        if row["status"] not in ("RUNNING", "QUEUED"):
            print(
                row["status"],
                row.get("answer"),
                [
                    s["metadata"]["tool"]
                    for s in api(path + "/steps")
                    if s["event_type"] == "TOOL_FINISHED"
                ],
            )
            if expected not in (row.get("answer") or ""):
                raise RuntimeError("演示结果与预期不符")
            return
        time.sleep(0.1)
    raise TimeoutError("等待任务超时")


if __name__ == "__main__":
    if api("/config")["llm_provider"] != "fake":
        raise SystemExit("请先切换到 fake 模式")
    account = api(
        "/auth/register", {"username": "demo-" + uuid4().hex, "password": uuid4().hex}
    )
    AUTH["Authorization"] = "Bearer " + account["token"]
    a, b = [api("/sessions", {"title": t})["session_id"] for t in ("出行", "工作")]
    ask(a, "查广州明天天气，如果下雨就提醒我带伞", "带伞")
    ask(b, "写周报并添加提交周报待办", "提交周报")
    ask(a, "刚才记了什么", "带伞")
    ask(b, "列出待办", "提交周报")
    ask(a, "深圳呢", "晴")
    ask(a, "计算 128*36", "4608")
    ask(b, "搜索周报", "周报模板")
