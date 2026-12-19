from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from mini_agent.db.repositories.tools import change_todo, prior_add
from mini_agent.errors import ToolError
from mini_agent.tools.base import Args


class Todo(Args):
    action: Literal["add", "list", "update", "complete", "delete"]
    id: str | None = Field(default=None, min_length=1, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    due_at: str | None = None


async def todo(args, db, run):
    sid = run["session_id"]
    action = args.action
    fields = args.model_fields_set - {"action"}
    allowed = {
        "add": {"title", "due_at"},
        "list": set(),
        "update": {"id", "title", "due_at"},
        "complete": {"id"},
        "delete": {"id"},
    }
    if fields - allowed[action] or ("title" in fields and not args.title):
        raise ToolError("请核对操作参数和待办标题")
    due = args.due_at
    if due is not None:
        try:
            dt = datetime.fromisoformat(due)
            if not dt.tzinfo:
                raise ValueError
            due = dt.astimezone(UTC).replace(tzinfo=None)
        except (ValueError, OverflowError):
            raise ToolError("截止时间须含时区，如 2026-12-20T09:00:00+08:00") from None
    if action == "add" and not args.title:
        raise ToolError("请先询问待办标题")
    if action not in {"add", "list"} and not args.id:
        raise ToolError("请先列出待办并向用户确认 ID")
    if action == "update" and not fields - {"id"}:
        raise ToolError("请提供要更新的内容")
    if action == "add":
        existing = await prior_add(db, run, args.title, due)
        if existing:
            return dict(existing, created_by_action="add", reused=True)
    result = await change_todo(db, sid, args, due)
    if result is None:
        raise ToolError("当前会话中找不到该待办")
    if action == "add":
        result["created_by_action"] = "add"
    return result
