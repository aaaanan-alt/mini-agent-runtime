from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["ok"]


@router.get("/health", tags=["health"])
async def health() -> HealthResponse:
    """Check HTTP service liveness without calling external services."""
    return HealthResponse(status="ok")
