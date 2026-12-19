import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from mini_agent.api.auth import identity
from mini_agent.db.models import runs, steps
from mini_agent.db.repositories.sessions import owned
from mini_agent.errors import KeyConflict

router = APIRouter(tags=["会话与任务"])


User = Annotated[str, Depends(identity)]


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class CreateSession(Input):
    title: str | None = Field(None, max_length=255)


class Submit(Input):
    message: str = Field(min_length=1, max_length=32000)


def public(row):
    return {
        k: v
        for k, v in row.items()
        if k not in {"active_session", "input_hash", "request_key"}
    }


@router.post("/sessions", status_code=201)
async def create(request: Request, user: User, body: CreateSession):
    sid = await request.app.state.store.create(user, body.title)
    return {"session_id": sid, "title": body.title}


@router.get("/sessions")
async def sessions(request: Request, user: User):
    return await request.app.state.store.sessions(user)


@router.get("/sessions/{sid}")
async def session(request: Request, user: User, sid: str):
    async with request.app.state.store.read() as db:
        row = await owned(db, user, sid)
        return {
            k: row[k]
            for k in ("id", "title", "created_at", "updated_at", "summarized_until")
        }


@router.get("/sessions/{sid}/messages")
async def history(request: Request, user: User, sid: str):
    return await request.app.state.store.history(user, sid)


@router.post("/sessions/{sid}/runs", status_code=202)
async def submit(
    request: Request,
    user: User,
    sid: str,
    body: Submit,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=191)] = None,
):
    try:
        rid = await request.app.state.queue.submit(
            user, sid, body.message, idempotency_key
        )
    except KeyConflict as exc:
        raise HTTPException(409, "请求键对应不同内容") from exc
    state = await request.app.state.store.get(user, rid)
    return {"run_id": rid, "status": state["status"], "message": "任务已接收"}


@router.get("/sessions/{sid}/runs")
async def list_runs(request: Request, user: User, sid: str):
    async with request.app.state.store.read() as db:
        await owned(db, user, sid)
        rows = await db.execute(
            select(runs).where(runs.c.session_id == sid).order_by(runs.c.sequence)
        )
        return [public(row) for row in rows.mappings()]


MESSAGES = {
    "MODEL_ERROR": "模型请求失败，请检查服务和配置",
    "RESPONSE_ERROR": "模型响应无效",
    "ROUND_LIMIT": "已达到模型轮次上限",
    "TOOL_LIMIT": "工具调用次数超限",
    "CONTEXT_LIMIT": "必要上下文超出预算",
    "RUN_TIMEOUT": "运行时间不足",
    "QUEUE_TIMEOUT": "任务排队超时",
    "NO_PROGRESS": "多轮执行没有进展",
    "CANCELLED": "任务已取消",
    "RESTART": "上次运行被中断",
    "TOOL_CONFLICT": "工具调用 ID 冲突",
}


@router.get("/runs/{rid}")
async def get_run(request: Request, user: User, rid: str):
    row = public(await request.app.state.store.get(user, rid))
    row["answer"] = row.pop("final_answer")
    if row["error_code"]:
        row["message"] = MESSAGES.get(row["error_code"], "任务执行异常")
    return row


@router.get("/runs/{rid}/steps")
async def timeline(request: Request, user: User, rid: str):
    store = request.app.state.store
    await store.get(user, rid)
    async with store.read() as db:
        rows = await db.execute(
            select(steps).where(steps.c.run_id == rid).order_by(steps.c.step_index)
        )
        return [
            dict(row, metadata=json.loads(row["metadata"] or "{}"))
            for row in rows.mappings()
        ]
