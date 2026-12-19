import pytest
from fastapi.testclient import TestClient

from mini_agent.config import Settings
from mini_agent.main import create_app


@pytest.fixture
def client():
    settings = Settings(
        _env_file=None,
        llm_provider="fake",
        deepseek_model="deepseek-flash",
        deepseek_api_key="test-only-secret",
        llm_timeout_seconds=30,
    )

    return TestClient(create_app(settings))


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_get_config(client):
    response = client.get("/config")

    assert response.status_code == 200

    assert response.json() == {
        "llm_provider": "fake",
        "model": "deepseek-flash",
        "timeout_seconds": 30,
    }


def test_config_does_not_expose_api_key(client):
    response = client.get("/config")

    assert response.status_code == 200
    assert "deepseek_api_key" not in response.json()
    assert "test-only-secret" not in response.text


def test_unknown_route(client):
    response = client.get("/unknown")

    assert response.status_code == 404


def test_health_rejects_post(client):
    response = client.post("/health")

    assert response.status_code == 405


def test_chat_assets(client):
    page = client.get("/")
    assert page.status_code == 200
    for name in ("chat.css", "chat.js"):
        path = f"/assets/{name}"
        assert path in page.text
        assert client.get(path).status_code == 200
    assert "/" not in client.get("/openapi.json").json()["paths"]
    assert client.get("/docs").status_code == 200
