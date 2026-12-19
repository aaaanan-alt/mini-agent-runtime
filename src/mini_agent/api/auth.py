import asyncio
import secrets
from hashlib import pbkdf2_hmac
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from mini_agent.db.common import digest, now, one, uid
from mini_agent.db.models import accounts

router = APIRouter(prefix="/auth", tags=["账号"])
Credentials = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
]


class Account(BaseModel):
    username: str = Field(pattern=r"^[\p{L}\p{N}_.-]{1,48}$")
    password: SecretStr = Field(min_length=8, max_length=128)


def identity(request: Request, credentials: Credentials):
    if not credentials:
        raise HTTPException(401)
    tokens = request.app.state.tokens
    key = digest(credentials.credentials)
    account = tokens.get(key)
    if not account or account[1] <= monotonic():
        tokens.pop(key, None)
        raise HTTPException(401)
    if not getattr(request.app.state, "queue", None):
        raise HTTPException(503)
    return account[0]


async def derive(body, salt):
    return (
        await asyncio.to_thread(
            pbkdf2_hmac,
            "sha256",
            body.password.get_secret_value().encode(),
            bytes.fromhex(salt),
            600_000,
        )
    ).hex()


def issue(request, owner, username):
    # Single-worker runtime. A restart invalidates all outstanding logins.
    tokens = request.app.state.tokens
    current = monotonic()
    for key, (_, expiry) in list(tokens.items()):
        if expiry <= current:
            tokens.pop(key)
    token = secrets.token_urlsafe(32)
    tokens[digest(token)] = (owner, current + 8 * 3600)
    return JSONResponse(
        {"token": token, "username": username}, headers={"Cache-Control": "no-store"}
    )


@router.post("/register")
async def register(request: Request, body: Account):
    salt = secrets.token_hex(16)
    hashed = await derive(body, salt)
    owner = uid()
    try:
        async with request.app.state.store.write() as db:
            await db.execute(
                accounts.insert().values(
                    id=owner,
                    username=body.username,
                    salt=salt,
                    password_hash=hashed,
                    created_at=now(),
                )
            )
    except IntegrityError:
        return JSONResponse(
            {
                "error": {
                    "code": "USERNAME_TAKEN",
                    "message": "用户名已被使用，请登录或换一个用户名",
                }
            },
            status_code=409,
        )
    return issue(request, owner, body.username)


@router.post("/login")
async def login(request: Request, body: Account):
    async with request.app.state.store.read() as db:
        row = await one(
            db, select(accounts).where(accounts.c.username == body.username)
        )
    hashed = await derive(body, row["salt"] if row else secrets.token_hex(16))
    if not row or not secrets.compare_digest(hashed, row["password_hash"]):
        return JSONResponse(
            {"error": {"code": "LOGIN_FAILED", "message": "用户名或密码错误"}},
            status_code=401,
        )
    return issue(request, row["id"], row["username"])


@router.post("/logout")
async def logout(request: Request, credentials: Credentials):
    if credentials:
        request.app.state.tokens.pop(digest(credentials.credentials), None)
    return Response(status_code=204)
