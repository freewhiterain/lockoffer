import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import app


@pytest.mark.asyncio
async def test_health_returns_success_envelope_with_request_id() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"code", "message", "data", "request_id"}
    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["data"] == {"status": "healthy"}
    assert body["request_id"].startswith("req_")


def test_settings_reads_environment_overrides(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-with-at-least-32-characters")

    settings = Settings(_env_file=None)

    assert settings.app_env == "test"
    assert settings.database_url.endswith("/test")


def test_production_rejects_development_secret() -> None:
    try:
        Settings(
            app_env="production",
            secret_key="development-only-change-me",
            _env_file=None,
        )
    except ValueError as error:
        assert "SECRET_KEY" in str(error)
    else:
        raise AssertionError("production settings accepted the development secret")
