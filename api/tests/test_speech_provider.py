from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.providers.speech import (
    DashScopeFileSpeechProvider,
    MockSpeechProvider,
    TranscriptSegment,
    create_speech_provider,
    create_user_asr_provider,
)


def test_speech_provider_factory_selects_configured_provider() -> None:
    mock = create_speech_provider(Settings(speech_provider="mock"))
    dashscope = create_speech_provider(
        Settings(
            speech_provider="dashscope",
            dashscope_api_key="test-key",
            dashscope_asr_base_url="https://dashscope.example/api/v1",
        )
    )

    assert isinstance(mock, MockSpeechProvider)
    assert isinstance(dashscope, DashScopeFileSpeechProvider)


def test_realtime_key_does_not_silently_enable_paid_file_transcription() -> None:
    config = {"asr_provider": "dashscope"}
    user = SimpleNamespace(preferences={"_speech_config": config})
    settings = Settings(speech_provider="mock", dashscope_api_key="realtime-only")
    with pytest.raises(ValueError, match="DASHSCOPE_API_KEY"):
        create_user_asr_provider(user, settings)

    settings.speech_provider = "dashscope"
    assert isinstance(create_user_asr_provider(user, settings), DashScopeFileSpeechProvider)
    settings.speech_provider = "mock"
    config["dashscope_api_key"] = "personal"
    assert isinstance(create_user_asr_provider(user, settings), DashScopeFileSpeechProvider)


def test_nonfinite_transcript_time_cannot_reach_the_report() -> None:
    with pytest.raises(ValidationError):
        TranscriptSegment(start_seconds=0, end_seconds=float("inf"), speaker="speaker_0", text="ok")


@pytest.mark.parametrize("model", ["paraformer-v2", "qwen-audio-3.1-asr-flash-filetrans"])
@pytest.mark.asyncio
async def test_dashscope_file_asr_uploads_audio_and_returns_diarized_segments(model: str) -> None:
    requests: list[httpx.Request] = []
    task_queries = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal task_queries
        requests.append(request)
        if request.url.path == "/api/v1/uploads":
            assert request.url.params["action"] == "getPolicy"
            assert request.url.params["model"] == model
            return httpx.Response(
                200,
                json={
                    "data": {
                        "upload_dir": "temporary/recordings",
                        "oss_access_key_id": "oss-key",
                        "signature": "oss-signature",
                        "policy": "oss-policy",
                        "x_oss_object_acl": "private",
                        "x_oss_forbid_overwrite": "true",
                        "upload_host": "https://oss-cn-beijing.aliyuncs.com",
                    }
                },
            )
        if request.url.host == "oss-cn-beijing.aliyuncs.com":
            body = await request.aread()
            assert b"lockoffer-" in body
            assert b'name="key"' in body
            assert b"ID3mock audio" in body
            return httpx.Response(200)
        if request.url.path == "/api/v1/services/audio/asr/transcription":
            assert request.headers["X-DashScope-Async"] == "enable"
            assert request.headers["X-DashScope-OssResourceResolve"] == "enable"
            payload = json.loads(await request.aread())
            assert payload["model"] == model
            assert payload["parameters"]["diarization_enabled"] is True
            assert payload["parameters"]["speaker_count"] == 2
            assert payload["parameters"]["timestamp_alignment_enabled"] is True
            assert payload["input"]["file_urls"][0].startswith("oss://temporary/recordings/")
            return httpx.Response(200, json={"output": {"task_id": "task-1"}})
        if request.url.path == "/api/v1/tasks/task-1":
            task_queries += 1
            if task_queries == 1:
                return httpx.Response(
                    200,
                    json={"output": {"task_id": "task-1", "task_status": "RUNNING"}},
                )
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_id": "task-1",
                        "task_status": "SUCCEEDED",
                        "results": [
                            {
                                "subtask_status": "SUCCEEDED",
                                "transcription_url": (
                                    "https://dashscope-result.oss-cn-beijing.aliyuncs.com/"
                                    "transcript.json"
                                ),
                            }
                        ],
                    }
                },
            )
        if request.url.host == "dashscope-result.oss-cn-beijing.aliyuncs.com":
            return httpx.Response(
                200,
                json={
                    "transcripts": [
                        {
                            "sentences": [
                                {
                                    "begin_time": 1000,
                                    "end_time": 2500,
                                    "speaker_id": 0,
                                    "text": "请介绍项目中的故障恢复方案。",
                                },
                                {
                                    "begin_time": 2600,
                                    "end_time": 5200,
                                    "speaker_id": 1,
                                    "text": "我用 AOF 和故障演练验证恢复时间。",
                                },
                            ]
                        }
                    ]
                },
            )
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        provider = DashScopeFileSpeechProvider(
            api_key="test-key",
            model=model,
            api_base_url="https://dashscope.example/api/v1",
            http_client=client,
            poll_interval=0,
            max_poll_attempts=3,
        )
        result = await provider.transcribe(
            b"ID3mock audio",
            filename="speakerless-interview.mp3",
        )

    assert [(item.speaker, item.start_seconds, item.end_seconds) for item in result] == [
        ("speaker_0", 1.0, 2.5),
        ("speaker_1", 2.6, 5.2),
    ]
    assert result[1].text == "我用 AOF 和故障演练验证恢复时间。"
    assert task_queries == 2
    assert len(requests) == 6


@pytest.mark.asyncio
async def test_dashscope_failed_subtask_returns_sanitized_error() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/uploads":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "upload_dir": "temporary",
                        "oss_access_key_id": "oss-key",
                        "signature": "oss-signature",
                        "policy": "oss-policy",
                        "x_oss_object_acl": "private",
                        "x_oss_forbid_overwrite": "true",
                        "upload_host": "https://oss-cn-beijing.aliyuncs.com",
                    }
                },
            )
        if request.url.host == "oss-cn-beijing.aliyuncs.com":
            return httpx.Response(200)
        if request.url.path == "/api/v1/services/audio/asr/transcription":
            return httpx.Response(200, json={"output": {"task_id": "task-failed"}})
        if request.url.path == "/api/v1/tasks/task-failed":
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "results": [
                            {
                                "subtask_status": "FAILED",
                                "message": "provider diagnostics may contain sensitive data",
                            }
                        ],
                    }
                },
            )
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        provider = DashScopeFileSpeechProvider(
            api_key="test-key",
            model="paraformer-v2",
            api_base_url="https://dashscope.example/api/v1",
            http_client=client,
            poll_interval=0,
            max_poll_attempts=1,
        )
        with pytest.raises(RuntimeError, match="DashScope transcription failed") as error:
            await provider.transcribe(b"ID3mock audio", filename="recording.mp3")

    assert "sensitive data" not in str(error.value)
