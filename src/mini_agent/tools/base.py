from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


@dataclass(frozen=True)
class Tool:
    description: str
    params: type[Args]
    handler: Callable
    transactional: bool = False
    timeout: float = 5
    max_chars: int = 8000
