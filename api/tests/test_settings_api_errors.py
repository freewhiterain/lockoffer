from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.v1 import offers, settings, speech
from app.core.security import create_token
from app.models import User

MODELS = "/api/v1/settings/models"
PING = "/api/v1/settings/ai-ping"
SPEECH = "/api/v1/settings/speech"
OFFERS = "/api/v1/offers"
PROFILE = {"name": "面试助手", "base_url": "https://example.org/v1", "model_fast": "small"}


@pytest.fixture(autouse=True)
async def owner(client, db_session):
    user = User(email="settings@example.org", name="练习者", password_hash="unused")
    db_session.add(user)
    await db_session.commit()
    token = create_token(str(user.id), token_type="access")
    client.headers["Authorization"] = f"Bearer {token}"
    return user


def _error(response, status=400, code=40001):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code and body["message"] and body["data"] is None
    assert body["request_id"] == response.headers["X-Request-ID"]


async def test_model_changes_persist_after_reloading_and_bad_edits_are_atomic(client, db_session):
    first = await client.post(MODELS, json={**PROFILE, "set_active": True})
    assert first.status_code == 201
    profile_id = first.json()["data"]["active_profile_id"]
    path = f"{MODELS}/{profile_id}"
    second = await client.post(MODELS, json={**PROFILE, "name": "备用"})
    assert second.status_code == 201
    db_session.expire_all()
    saved = (await client.get(MODELS)).json()["data"]
    assert [p["name"] for p in saved["profiles"]] == ["面试助手", "备用"]
    patch = await client.patch(path, json={"model_fast": "updated", "model_strong": None})
    assert patch.status_code == 200
    db_session.expire_all()
    saved = (await client.get(MODELS)).json()["data"]
    profile = saved["profiles"][0]
    assert profile["model_fast"] == profile["model_strong"] == "updated"
    for invalid in (
        {"name": None},
        {"base_url": None},
        {"model_fast": "  "},
        {"model_strong": " "},
    ):
        _error(await client.patch(path, json={"name": "不应保存", **invalid}))
        assert (await client.get(MODELS)).json()["data"] == saved


async def test_unavailable_model_and_incomplete_ping_never_call_provider(client, monkeypatch):
    complete = AsyncMock(side_effect=AssertionError("unexpected call"))
    monkeypatch.setattr(settings.OpenAICompatibleProvider, "complete", complete)
    _error(await client.post(MODELS, json={**PROFILE, "name": "   "}))
    _error(await client.post(MODELS, json={**PROFILE, "base_url": "not a URL"}))
    _error(await client.patch(f"{MODELS}/missing", json={"name": "A"}), 404, 40401)
    _error(await client.delete(f"{MODELS}/missing"), 404, 40401)
    missing = {"profile_id": "missing"}
    _error(await client.post(f"{MODELS}/active", json=missing), 404, 40401)
    _error(await client.post(PING, json=missing), 404, 40401)
    _error(await client.post(PING, json={**missing, "model": "x"}))
    _error(await client.post(PING, json={"base_url": PROFILE["base_url"]}))
    complete.assert_not_awaited()
    assert (await client.get(MODELS)).json()["data"]["profiles"] == []


async def test_model_ping_handles_outage_without_changing_active_model(client, monkeypatch):
    complete = AsyncMock(side_effect=TimeoutError("upstream unavailable"))
    monkeypatch.setattr(settings.OpenAICompatibleProvider, "complete", complete)
    response = await client.post(PING, json={"base_url": PROFILE["base_url"], "model": "temp"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert not data["ok"] and data["error"] and "upstream unavailable" not in response.text
    complete.assert_awaited_once()
    assert (await client.get(MODELS)).json()["data"]["active_profile_id"] == "default"


async def test_invalid_speech_settings_do_not_replace_saved_values(client):
    initial = (await client.get(SPEECH)).json()["data"]
    for bad in (
        {"asr_provider": "unknown"},
        {"tts_provider": "unknown"},
        {"tts_voice": "含空格 A"},
        {"asr_model": " "},
        {"local_asr_url": "relative/path"},
        {"asr_base_url": "http://example.org:invalid"},
        {"vad_silence_ms": 100},
        {"clear_asr_api_key": True, "asr_api_key": "sample"},
        {"clear_dashscope_api_key": True, "dashscope_api_key": "sample"},
    ):
        _error(await client.put(SPEECH, json=bad))
    assert (await client.get(SPEECH)).json()["data"] == initial


async def test_speech_rejects_unusable_input_and_translates_provider_errors(client, monkeypatch):
    synth = AsyncMock(side_effect=TimeoutError("synthesis unavailable"))
    transcribe = AsyncMock(side_effect=TimeoutError("transcription unavailable"))
    monkeypatch.setattr(speech, "synthesize_edge_tts", synth)
    monkeypatch.setattr(
        speech, "create_user_asr_provider", lambda *_: SimpleNamespace(transcribe=transcribe)
    )
    monkeypatch.setattr(speech, "MAX_ASR_AUDIO_BYTES", 4)
    tts = "/api/v1/speech/tts"
    asr = "/api/v1/speech/transcribe"
    _error(await client.post(tts, json={"text": "朗读", "voice": "bad voice"}))
    synth.assert_not_awaited()
    _error(await client.post(tts, json={"text": "朗读"}), 503, 50301)
    synth.assert_awaited_once()
    for audio, provider, status, code in (
        (b"", "local_sensevoice", 400, 40011),
        (b"12345", "local_sensevoice", 413, 41301),
        (b"123", "unsupported", 400, 40001),
        (b"123", "local_sensevoice", 503, 50302),
    ):
        response = await client.post(
            asr, files={"file": ("a.wav", audio)}, data={"provider": provider}
        )
        _error(response, status, code)
        assert "transcription unavailable" not in response.text
    transcribe.assert_awaited_once()


async def test_offer_errors_preserve_saved_records_and_fallback_on_model_timeout(
    client, db_session, monkeypatch
):
    _error(await client.post(f"{OFFERS}/compare-ai", json={}))
    _error(await client.delete(f"{OFFERS}/missing"), 404, 40401)
    _error(await client.put(f"{OFFERS}/weights", json={"team": -1}))
    for company, base in [("甲", 20), ("乙", 30)]:
        response = await client.post(
            OFFERS, json={"company": company, "role": "后端", "base_monthly_k": base}
        )
        assert response.status_code == 201
    db_session.expire_all()
    saved = (await client.get(OFFERS)).json()["data"]
    assert [item["company"] for item in saved["items"]] == ["乙", "甲"]
    provider = SimpleNamespace(complete_structured=AsyncMock(side_effect=TimeoutError))
    profile = SimpleNamespace(profile_id="sample", model_strong="demo", provider=provider)
    monkeypatch.setattr(offers, "resolve_user_llm", lambda *_: profile)
    response = await client.post(f"{OFFERS}/compare-ai", json={})
    data = response.json()["data"]
    assert data["used_fallback"] and data["recommended_company"] == "乙 · 后端"
    provider.complete_structured.assert_awaited_once()
    assert (await client.get(OFFERS)).json()["data"] == saved
