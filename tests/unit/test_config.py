from pathlib import Path

import pytest
from pydantic import ValidationError

from mini_agent.config import Settings


@pytest.fixture(autouse=True)
def isolate_settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for field in Settings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
        monkeypatch.delenv(field, raising=False)


def test_offline_defaults_and_example():
    assert Settings().llm_provider == "fake"
    example = Path(__file__).resolve().parents[2] / ".env.example"
    settings = Settings(_env_file=example)
    assert settings.llm_provider == "fake"
    assert not settings.deepseek_api_key


def test_environment_overrides_dotenv(monkeypatch):
    Path(".env").write_text("LLM_TIMEOUT_SECONDS=12", encoding="utf-8-sig")
    assert Settings().llm_timeout_seconds == 12
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "20")
    assert Settings().llm_timeout_seconds == 20


@pytest.mark.parametrize("key", [None, "", "   "])
def test_real_provider_requires_key(key):
    with pytest.raises(ValidationError, match="DEEPSEEK_API_KEY"):
        Settings(llm_provider="deepseek", deepseek_api_key=key)


def test_secret_not_in_output_or_error(monkeypatch):
    marker = "sample-only-marker"
    monkeypatch.setenv("DEEPSEEK_API_KEY", marker)
    settings = Settings(llm_provider="deepseek")
    assert marker not in repr(settings)
    assert "deepseek_api_key" not in settings.model_dump()
    assert marker not in settings.model_dump_json()
    with pytest.raises(ValidationError) as error:
        Settings(llm_provider="invalid")
    assert marker not in str(error.value)


@pytest.mark.parametrize("line", ["LLM_TIMEOUT_SECONDS=0", "LLM_PROVDER=fake"])
def test_invalid_dotenv_fails_fast(line):
    Path(".env").write_text(line, encoding="utf-8")
    with pytest.raises(ValidationError):
        Settings()


def test_db_password_hidden_and_budget_validation():
    s = Settings(db_password="test-hidden-only")
    assert "test-hidden-only" not in repr(s) + s.model_dump_json()
    with pytest.raises(ValidationError):
        Settings(llm_max_retries=-1)
