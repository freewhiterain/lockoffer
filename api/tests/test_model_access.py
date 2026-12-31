import asyncio
from uuid import uuid4

from pydantic import SecretStr

from app.core.config import Settings, get_settings, model_scope
from app.providers.embedding import MockEmbeddingProvider, create_embedding_provider
from app.providers.llm import MockLLMProvider, create_llm_provider, resolve_user_llm
from app.providers.speech import MockSpeechProvider, create_speech_provider


def configured(owner):
    return Settings(
        _env_file=None,
        app_env="production",
        secret_key=SecretStr("a" * 40),
        internal_render_token=SecretStr("b" * 40),
        model_owner_id=owner,
        llm_api_key=SecretStr("text-fixture"),
        llm_provider="openai_compatible",
        embedding_api_key=SecretStr("vector-fixture"),
        speech_provider="dashscope",
        dashscope_api_key=SecretStr("voice-fixture"),
        qwen_realtime_user_ids=frozenset([owner]) if owner else frozenset(),
    )


def test_explicit_settings_cannot_promote_anonymous_requests():
    for settings in (configured(None), configured(uuid4())):
        assert isinstance(create_llm_provider(settings), MockLLMProvider)
        assert isinstance(create_speech_provider(settings), MockSpeechProvider)
        assert isinstance(create_embedding_provider(settings), MockEmbeddingProvider)
        assert resolve_user_llm(None, settings).provider_kind == "mock"


async def test_request_scoped_credentials(monkeypatch):
    owner = uuid4()
    settings = configured(owner)
    monkeypatch.setattr("app.core.config._server_settings", lambda: settings)

    async def task(uid):
        with model_scope(uid):
            await asyncio.sleep(0)
            cfg = get_settings()
            return cfg.llm_provider, cfg.qwen_available(owner), bool(cfg.embedding_api_key)

    a, b = await asyncio.gather(task(owner), task(uuid4()))
    assert a == ("openai_compatible", True, True)
    assert b == ("mock", False, False)
    assert get_settings().speech_provider == "mock"


async def test_status_uses_verified_identity(client, api_user, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "model_owner_id", uuid4())
    monkeypatch.setattr(settings, "llm_provider", "openai_compatible")
    monkeypatch.setattr(settings, "llm_api_key", SecretStr("test-only"))
    url = "/api/v1/settings/ai-status"
    result = await client.get(url)
    assert result.json()["data"]["llm_provider"] == "mock"
    assert not result.json()["data"]["llm_api_key_configured"]
    monkeypatch.setattr(settings, "model_owner_id", api_user.id)
    result = await client.get(url)
    assert result.json()["data"]["llm_provider"] == "openai_compatible"
    assert "test-only" not in result.text
    assert get_settings().llm_provider == "mock"
