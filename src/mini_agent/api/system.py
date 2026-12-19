from fastapi import APIRouter, Request
from pydantic import BaseModel

from mini_agent.config import Settings

router = APIRouter()


class ConfigResponse(BaseModel):
    llm_provider: str
    model: str
    timeout_seconds: int


@router.get("/config", tags=["system"])
async def get_config(request: Request) -> ConfigResponse:
    settings: Settings = request.app.state.settings

    return ConfigResponse(
        llm_provider=settings.llm_provider,
        model=settings.deepseek_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )
