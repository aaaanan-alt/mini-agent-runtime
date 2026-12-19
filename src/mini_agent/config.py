"""Application settings loaded once at startup."""

from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8-sig",
        extra="forbid",
        hide_input_in_errors=True,
        str_strip_whitespace=True,
    )

    llm_provider: Literal["fake", "deepseek"] = "fake"
    deepseek_model: str = Field(default="deepseek-flash", min_length=1)
    deepseek_api_key: SecretStr | None = Field(default=None, repr=False, exclude=True)
    llm_timeout_seconds: int = Field(default=30, gt=0)

    db_host: str = "127.0.0.1"
    db_port: int = Field(default=3307, gt=0, le=65535)
    db_name: str = "mini_agent"
    db_user: str = "agent"
    db_password: SecretStr = Field(
        default=SecretStr("local-demo-only"), exclude=True, repr=False
    )
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    run_timeout_seconds: int = Field(default=90, gt=0)
    max_model_rounds: int = Field(default=8, gt=0)
    max_tool_calls: int = Field(default=12, ge=0)
    tool_timeout_seconds: int = Field(default=5, gt=0)
    max_no_progress: int = Field(default=3, gt=0)
    max_concurrent_runs: int = Field(default=5, gt=0)
    session_queue_limit: int = Field(default=10, gt=0)
    global_queue_limit: int = Field(default=100, gt=0)
    queue_timeout_seconds: int = Field(default=300, gt=0)

    context_tokens: int = Field(default=16000, gt=0)
    output_tokens: int = Field(default=2000, gt=0)
    recent_runs: int = Field(default=6, gt=0)
    compress_trigger: float = Field(default=0.8, gt=0, le=1)
    compress_target: float = Field(default=0.6, gt=0, le=1)

    @model_validator(mode="after")
    def validate_credentials(self) -> "Settings":
        if (
            self.output_tokens >= self.context_tokens
            or self.compress_target >= self.compress_trigger
        ):
            raise ValueError("上下文预算或压缩阈值无效")
        if self.llm_provider == "deepseek":
            key = self.deepseek_api_key
            if key is None or not key.get_secret_value().strip():
                raise ValueError("使用 DeepSeek 时，请配置 DEEPSEEK_API_KEY。")
        return self
