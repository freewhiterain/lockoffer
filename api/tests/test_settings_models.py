from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.models import User
from app.providers.llm import OpenAICompatibleProvider, resolve_user_llm


async def _register(client: AsyncClient) -> tuple[dict[str, str], dict[str, Any]]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "models@example.com", "password": "CorrectHorse123", "name": "Lin"},
    )
    assert response.status_code == 201
    data = response.json()["data"]
    return {"Authorization": f"Bearer {data['access_token']}"}, data


def _profile_payload(**overrides: Any) -> dict[str, Any]:
    return {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1/chat/completions/",
        "api_key": "sk-secret-1234",
        "model_fast": "deepseek-chat",
        "model_strong": "deepseek-reasoner",
        **overrides,
    }


@pytest.mark.asyncio
async def test_models_default_state(client: AsyncClient) -> None:
    headers, _ = await _register(client)
    response = await client.get("/api/v1/settings/models", headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["active_profile_id"] == "default"
    assert data["default_profile"]["id"] == "default"
    assert data["default_profile"]["is_default"] is True
    assert data["profiles"] == []


@pytest.mark.asyncio
async def test_create_profile_masks_key_and_auth_me_does_not_leak_it(
    client: AsyncClient,
) -> None:
    headers, _ = await _register(client)
    response = await client.post(
        "/api/v1/settings/models", headers=headers, json=_profile_payload(set_active=True)
    )

    assert response.status_code == 201
    data = response.json()["data"]
    profile = data["profiles"][0]
    assert profile["base_url"] == "https://api.deepseek.com/v1"
    assert profile["api_key_masked"] == "sk-****1234"
    assert "api_key" not in profile
    assert "sk-secret-value-1234" not in str(data)
    me = await client.get("/api/v1/auth/me", headers=headers)
    assert "sk-secret-1234" not in me.text
    assert "_llm_config" not in me.text


@pytest.mark.asyncio
async def test_patch_profile_preserves_key_when_omitted(client: AsyncClient) -> None:
    headers, _ = await _register(client)
    created = await client.post(
        "/api/v1/settings/models", headers=headers, json=_profile_payload()
    )
    profile_id = created.json()["data"]["profiles"][0]["id"]

    response = await client.patch(
        f"/api/v1/settings/models/{profile_id}",
        headers=headers,
        json={"name": "Updated", "model_fast": "deepseek-chat-v2"},
    )

    assert response.status_code == 200
    profile = response.json()["data"]["profiles"][0]
    assert profile["name"] == "Updated"
    assert profile["model_fast"] == "deepseek-chat-v2"
    assert profile["api_key_masked"] == "sk-****1234"


@pytest.mark.asyncio
async def test_switch_active_profile_updates_ai_status(client: AsyncClient) -> None:
    headers, _ = await _register(client)
    created = await client.post(
        "/api/v1/settings/models", headers=headers, json=_profile_payload()
    )
    profile_id = created.json()["data"]["profiles"][0]["id"]
    switched = await client.post(
        "/api/v1/settings/models/active",
        headers=headers,
        json={"profile_id": profile_id},
    )

    assert switched.status_code == 200
    status = (await client.get("/api/v1/settings/ai-status", headers=headers)).json()["data"]
    assert status["active_profile_id"] == profile_id
    assert status["active_profile_name"] == "DeepSeek"
    assert status["custom_profiles_count"] == 1
    assert status["llm_model_fast"] == "deepseek-chat"
    assert status["llm_model_strong"] == "deepseek-reasoner"
    assert status["llm_host"] == "api.deepseek.com"
    assert status["llm_api_key_configured"] is True


def test_resolve_user_llm_uses_active_custom_profile() -> None:
    user = User(
        email="llm@example.com",
        password_hash="unused",
        name="LLM",
        preferences={
            "_llm_config": {
                "active_profile_id": "custom-id",
                "profiles": [
                    {
                        "id": "custom-id",
                        "name": "Local",
                        "base_url": "http://localhost:11434/v1",
                        "api_key": "",
                        "model_fast": "qwen2.5:7b",
                        "model_strong": "qwen2.5:32b",
                        "reasoning_effort": None,
                    }
                ],
            }
        },
    )

    resolved = resolve_user_llm(user)

    assert isinstance(resolved.provider, OpenAICompatibleProvider)
    assert resolved.model_fast == "qwen2.5:7b"
    assert resolved.model_strong == "qwen2.5:32b"
    assert resolved.profile_id == "custom-id"
    assert resolved.base_url_host == "localhost"
    assert resolved.provider_kind == "openai_compatible"
    assert resolved.provider._headers() == {}


@pytest.mark.asyncio
async def test_delete_active_profile_falls_back_to_default(client: AsyncClient) -> None:
    headers, _ = await _register(client)
    created = await client.post(
        "/api/v1/settings/models", headers=headers, json=_profile_payload(set_active=True)
    )
    profile_id = created.json()["data"]["profiles"][0]["id"]

    response = await client.delete(f"/api/v1/settings/models/{profile_id}", headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["active_profile_id"] == "default"
    assert data["profiles"] == []


@pytest.mark.asyncio
async def test_ai_ping_draft_and_saved_profile(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, _ = await _register(client)
    seen: list[tuple[str, str | None]] = []

    class PingProvider:
        def __init__(
            self,
            *,
            base_url: str,
            api_key: str,
            default_model: str,
            reasoning_effort: str | None = None,
        ) -> None:
            del reasoning_effort
            seen.append((base_url, api_key))
            self.model = default_model

        async def complete(self, messages, *, model=None, temperature=0.2) -> str:
            del messages, temperature
            assert model == self.model
            return "pong"

    monkeypatch.setattr("app.api.v1.settings.OpenAICompatibleProvider", PingProvider)
    monkeypatch.setattr("app.providers.llm.OpenAICompatibleProvider", PingProvider)
    draft = await client.post(
        "/api/v1/settings/ai-ping",
        headers=headers,
        json={"base_url": "https://relay.example/v1", "api_key": "draft-key", "model": "fast"},
    )
    assert draft.status_code == 200
    assert draft.json()["data"]["ok"] is True
    assert seen[-1] == ("https://relay.example/v1", "draft-key")

    created = await client.post(
        "/api/v1/settings/models", headers=headers, json=_profile_payload()
    )
    profile_id = created.json()["data"]["profiles"][0]["id"]
    saved = await client.post(
        "/api/v1/settings/ai-ping",
        headers=headers,
        json={"profile_id": profile_id},
    )
    assert saved.status_code == 200
    assert saved.json()["data"]["ok"] is True

