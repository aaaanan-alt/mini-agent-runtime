from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    rounds: int = 8
    calls: int = 12
    seconds: float = 90
    request_seconds: float = 30
    unchanged: int = 3

    retries: int = 2

    @classmethod
    def from_settings(cls, settings):
        return cls(
            rounds=settings.max_model_rounds,
            calls=settings.max_tool_calls,
            seconds=settings.run_timeout_seconds,
            request_seconds=settings.llm_timeout_seconds,
            unchanged=settings.max_no_progress,
            retries=settings.llm_max_retries,
        )
