from contextlib import AsyncExitStack, asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from mini_agent.agent.runtime import Runtime
from mini_agent.api import auth, business, health, system
from mini_agent.config import Settings
from mini_agent.db.database import Store
from mini_agent.errors import MissingResource, QueueFull
from mini_agent.llm.deepseek import DeepSeekClient
from mini_agent.llm.demo import DemoClient
from mini_agent.scheduler import Scheduler


@asynccontextmanager
async def lifespan(app):
    cfg = app.state.settings
    async with AsyncExitStack() as stack:
        store = await stack.enter_async_context(Store(cfg))
        client = (
            DemoClient()
            if cfg.llm_provider == "fake"
            else await stack.enter_async_context(DeepSeekClient(cfg))
        )
        app.state.store = store
        app.state.queue = await stack.enter_async_context(
            Scheduler(Runtime(store, client))
        )
        try:
            yield
        finally:
            app.state.queue = None


def error(status, code, message):
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message}}
    )


def create_app(settings=None):
    app = FastAPI(
        title="Mini Agent Runtime",
        version=version("mini-agent-runtime"),
        lifespan=lifespan,
    )
    app.state.settings = settings or Settings()
    app.state.tokens = {}
    for mod in (health, system, auth, business):
        app.include_router(mod.router)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        code, msg = {
            401: ("UNAUTHORIZED", "请重新登录"),
            404: ("NOT_FOUND", "接口不存在"),
            405: ("METHOD_NOT_ALLOWED", "请求方法不支持"),
            409: ("KEY_CONFLICT", "相同请求键对应不同内容"),
            503: ("UNAVAILABLE", "任务服务尚未就绪"),
        }.get(exc.status_code, ("REQUEST_ERROR", "请求失败"))
        return error(exc.status_code, code, msg)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(422, "INVALID_INPUT", "请求参数无效，请检查字段、类型和长度")

    @app.exception_handler(MissingResource)
    async def missing(request, exc):
        return error(404, "RESOURCE_NOT_FOUND", "资源不存在或无权访问")

    @app.exception_handler(QueueFull)
    async def capacity(request, exc):
        return error(429, "QUEUE_FULL", "等待队列已满，请稍后再试")

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        return error(503, "DATABASE_UNAVAILABLE", "数据库暂时不可用")

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        return error(500, "INTERNAL_ERROR", "服务内部错误")

    web = Path(__file__).with_name("web")
    app.mount("/assets", StaticFiles(directory=web), name="assets")

    @app.get("/", include_in_schema=False)
    async def chat():
        return FileResponse(web / "index.html")

    return app


app = create_app()
