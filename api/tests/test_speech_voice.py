from __future__ import annotations

import json

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from app.api.v1 import speech as speech_routes
from app.core.config import get_settings
from app.providers.speech import LocalSenseVoiceASRProvider, OpenAICompatibleASRProvider


async def test_realtime_access_needs_server_key_account_and_explicit_consent(
    client, api_user, monkeypatch
):
    path = "/api/v1/settings/speech"
    settings = get_settings()
    monkeypatch.setattr(settings, "qwen_realtime_user_ids", frozenset())
    selected = {"qwen_dictation": True, "qwen_read_aloud": True}
    assert (await client.put(path, json=selected)).status_code == 403
    monkeypatch.setattr(settings, "qwen_realtime_user_ids", frozenset([api_user.id]))
    monkeypatch.setattr(settings, "dashscope_api_key", SecretStr(""))
    assert not (await client.get(path)).json()["data"]["qwen_available"]
    monkeypatch.setattr(settings, "dashscope_api_key", SecretStr("server-private"))
    initial = (await client.get(path)).json()["data"]
    assert initial["qwen_available"] and not initial["qwen_dictation"]
    assert not initial["qwen_read_aloud"]
    assert (await client.put(path, json={"qwen_dictation": "yes"})).status_code == 400
    saved = await client.put(path, json={**selected, "asr_provider": "local_sensevoice"})
    assert "server-private" not in saved.text
    assert saved.json()["data"]["qwen_dictation"]
    assert saved.json()["data"]["qwen_read_aloud"]
    monkeypatch.setattr(settings, "qwen_realtime_user_ids", frozenset())
    revoked = (await client.get(path)).json()["data"]
    assert not revoked["qwen_available"] and revoked["qwen_dictation"]
    assert (await client.put(path, json={"qwen_read_aloud": True})).status_code == 403
    disabled = await client.put(path, json={"qwen_dictation": False, "qwen_read_aloud": False})
    assert disabled.json()["data"]["asr_provider"] == "local_sensevoice"
    assert disabled.json()["data"]["tts_provider"] == "edge_tts"


async def _register(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "speech@example.com", "password": "secure-pass-123", "name": "Speech"},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_speech_settings_defaults_and_auth_me_never_exposes_keys(
    client: AsyncClient,
) -> None:
    headers = await _register(client)
    response = await client.get("/api/v1/settings/speech", headers=headers)
    assert response.status_code == 200
    config = response.json()["data"]
    assert config["asr_provider"] == "browser"
    assert config["tts_provider"] == "edge_tts"
    assert config["auto_vad"] is True

    saved = await client.put(
        "/api/v1/settings/speech",
        headers=headers,
        json={"asr_provider": "openai_compatible", "asr_api_key": "secret-openai-token"},
    )
    assert saved.status_code == 200
    data = saved.json()["data"]
    assert data["asr_api_key_configured"] is True
    assert data["asr_api_key_masked"].endswith("oken")
    assert "secret-openai-token" not in json.dumps(data)

    patched = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"preferences": {"theme": "light"}},
    )
    assert patched.status_code == 200
    persisted = await client.get("/api/v1/settings/speech", headers=headers)
    assert persisted.json()["data"]["asr_api_key_configured"] is True

    me = await client.get("/api/v1/auth/me", headers=headers)
    assert "_speech_config" not in json.dumps(me.json())
    assert "secret-openai-token" not in json.dumps(me.json())


@pytest.mark.asyncio
async def test_speech_settings_support_all_asr_engines_and_keep_omitted_keys(
    client: AsyncClient,
) -> None:
    headers = await _register(client)
    profiles = [
        ("openai_compatible", {"asr_api_key": "openai-secret"}),
        ("dashscope", {"dashscope_api_key": "dash-secret"}),
        ("local_sensevoice", {"local_asr_url": "http://asr.internal:8001/v1/audio/transcriptions"}),
    ]
    for provider, fields in profiles:
        response = await client.put(
            "/api/v1/settings/speech",
            headers=headers,
            json={"asr_provider": provider, **fields},
        )
        assert response.status_code == 200
        assert response.json()["data"]["asr_provider"] == provider
        body = json.dumps(response.json())
        assert "openai-secret" not in body
        assert "dash-secret" not in body

    response = await client.put(
        "/api/v1/settings/speech",
        headers=headers,
        json={"tts_voice": "zh-CN-XiaoxiaoNeural"},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["asr_api_key_configured"] is True
    assert data["dashscope_api_key_configured"] is True

    response = await client.put(
        "/api/v1/settings/speech",
        headers=headers,
        json={"clear_asr_api_key": True, "clear_dashscope_api_key": True},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["asr_api_key_configured"] is False
    assert data["dashscope_api_key_configured"] is False


@pytest.mark.asyncio
async def test_openai_compatible_asr_sends_multipart_and_parses_text() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        assert request.headers["authorization"] == "Bearer asr-token"
        body = await request.aread()
        assert b'name="model"' in body and b"SenseVoice" in body
        assert b'name="language"' in body and b'filename="voice.wav"' in body
        return httpx.Response(200, json={"text": "你好世界"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleASRProvider(
        base_url="https://asr.example/v1/",
        api_key="asr-token",
        model="SenseVoice",
        http_client=client,
    )
    try:
        segments = await provider.transcribe(b"audio", filename="voice.wav")
    finally:
        await client.aclose()
    assert [(segment.start_seconds, segment.end_seconds, segment.text) for segment in segments] == [
        (0.0, 0.0, "你好世界")
    ]


@pytest.mark.asyncio
async def test_local_sensevoice_supports_fun_asr_result_format() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/transcribe"
        assert b'name="files"' in await request.aread()
        return httpx.Response(200, json={"result": [{"text": "本地识别"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = LocalSenseVoiceASRProvider(
        endpoint_url="http://localhost:8001/transcribe",
        model="iic/SenseVoiceSmall",
        http_client=client,
    )
    try:
        segments = await provider.transcribe(b"audio", filename="voice.wav")
    finally:
        await client.aclose()
    assert [segment.text for segment in segments] == ["本地识别"]


@pytest.mark.asyncio
async def test_local_sensevoice_openai_compatible_endpoint_parses_text_field() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        return httpx.Response(200, json={"text": "OpenAI 格式"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = LocalSenseVoiceASRProvider(
        endpoint_url="http://localhost:8001/v1/audio/transcriptions",
        model="iic/SenseVoiceSmall",
        http_client=client,
    )
    try:
        segments = await provider.transcribe(b"audio")
    finally:
        await client.aclose()
    assert [segment.text for segment in segments] == ["OpenAI 格式"]


@pytest.mark.asyncio
async def test_tts_returns_mp3_and_browser_asr_is_rejected(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = await _register(client)

    async def fake_tts(text: str, *, voice: str, rate: str) -> bytes:
        assert (text, voice, rate) == ("你好", "zh-CN-YunxiNeural", "+0%")
        return b"fake-mp3"

    monkeypatch.setattr(speech_routes, "synthesize_edge_tts", fake_tts)
    tts = await client.post("/api/v1/speech/tts", headers=headers, json={"text": "你好"})
    assert tts.status_code == 200
    assert tts.headers["content-type"] == "audio/mpeg"
    assert tts.content == b"fake-mp3"

    transcribe = await client.post(
        "/api/v1/speech/transcribe",
        headers=headers,
        files={"file": ("voice.wav", b"wav-data", "audio/wav")},
    )
    assert transcribe.status_code == 400
    assert transcribe.json()["code"] == 40010


@pytest.mark.asyncio
async def test_transcribe_uses_saved_openai_compatible_asr(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = await _register(client)
    saved = await client.put(
        "/api/v1/settings/speech",
        headers=headers,
        json={"asr_provider": "openai_compatible", "asr_model": "FunAudioLLM/SenseVoiceSmall"},
    )
    assert saved.status_code == 200

    class StubProvider:
        async def transcribe(self, audio: bytes, *, filename: str, content_type: str):
            assert audio == b"wav-data"
            assert filename == "voice.wav"
            assert content_type == "audio/wav"
            from app.providers.speech import TranscriptSegment

            return [
                TranscriptSegment(
                    start_seconds=0,
                    end_seconds=1,
                    speaker="speaker_0",
                    text="转写成功",
                )
            ]

    monkeypatch.setattr(
        speech_routes,
        "create_user_asr_provider",
        lambda *args, **kwargs: StubProvider(),
    )
    response = await client.post(
        "/api/v1/speech/transcribe",
        headers=headers,
        files={"file": ("voice.wav", b"wav-data", "audio/wav")},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["text"] == "转写成功"
    assert data["provider"] == "openai_compatible"
    assert data["model"] == "FunAudioLLM/SenseVoiceSmall"
