from __future__ import annotations

import asyncio
import wave
from collections.abc import Sequence
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import PurePosixPath
from typing import Protocol
from urllib.parse import quote, urlparse
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings, get_settings


class TranscriptSegment(BaseModel):
    model_config = ConfigDict(frozen=True)

    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    speaker: str
    text: str


class SpeechProvider(Protocol):
    async def transcribe(
        self, audio: bytes, *, filename: str = "recording.wav"
    ) -> Sequence[TranscriptSegment]: ...

    async def synthesize(self, text: str) -> bytes: ...


class OpenAICompatibleASRProvider:
    """Transcribe audio through an OpenAI-compatible transcription endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
    ) -> None:
        base_url = base_url.strip().rstrip("/")
        self._url = (
            base_url
            if base_url.lower().endswith("/audio/transcriptions")
            else f"{base_url}/audio/transcriptions"
        )
        self._api_key = api_key.strip()
        self._model = model
        self._http_client = http_client
        self._timeout = timeout

    @asynccontextmanager
    async def _client(self):
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "recording.wav",
        content_type: str = "application/octet-stream",
    ) -> list[TranscriptSegment]:
        if not audio:
            raise ValueError("audio must not be empty")
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            async with self._client() as client:
                response = await client.post(
                    self._url,
                    headers=headers,
                    files={"file": (filename, audio, content_type)},
                    data={"model": self._model, "language": "zh"},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise RuntimeError("ASR transcription request failed") from error
        return _segments_from_asr_payload(payload)

    async def synthesize(self, text: str) -> bytes:
        del text
        raise NotImplementedError("ASR provider does not synthesize speech")


class LocalSenseVoiceASRProvider:
    """Transcribe with a local SenseVoice/FunASR or OpenAI-compatible endpoint."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        model: str,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._url = endpoint_url.strip()
        self._openai_format = "/audio/transcriptions" in self._url.lower()
        self._model = model
        self._http_client = http_client
        self._timeout = timeout

    @asynccontextmanager
    async def _client(self):
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "recording.wav",
        content_type: str = "application/octet-stream",
    ) -> list[TranscriptSegment]:
        if not audio:
            raise ValueError("audio must not be empty")
        files = (
            {"file": (filename, audio, content_type)}
            if self._openai_format
            else {"files": (filename, audio, content_type)}
        )
        data = {"model": self._model} if self._openai_format else {"lang": "auto"}
        try:
            async with self._client() as client:
                response = await client.post(self._url, files=files, data=data)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise RuntimeError("local ASR transcription request failed") from error
        return _segments_from_asr_payload(payload)

    async def synthesize(self, text: str) -> bytes:
        del text
        raise NotImplementedError("ASR provider does not synthesize speech")


def _segments_from_asr_payload(payload: object) -> list[TranscriptSegment]:
    if not isinstance(payload, dict):
        raise RuntimeError("ASR response must be a JSON object")
    raw_segments = payload.get("segments")
    if isinstance(raw_segments, list):
        segments: list[TranscriptSegment] = []
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            try:
                start = float(item.get("start_seconds", item.get("start", 0)) or 0)
                end = float(item.get("end_seconds", item.get("end", start)) or 0)
                segments.append(
                    TranscriptSegment(
                        start_seconds=max(start, 0),
                        end_seconds=max(end, 0),
                        speaker=str(item.get("speaker", "speaker_0")),
                        text=text,
                    )
                )
            except (TypeError, ValueError):
                continue
        if segments:
            return segments
    result = payload.get("result")
    if isinstance(result, list):
        texts = [
            str(item.get("text", "")).strip()
            for item in result
            if isinstance(item, dict) and str(item.get("text", "")).strip()
        ]
        text = "\n".join(texts)
    else:
        text = str(payload.get("text", "")).strip()
    if not text:
        raise RuntimeError("ASR response returned no usable transcript")
    return [TranscriptSegment(start_seconds=0, end_seconds=0, speaker="speaker_0", text=text)]


DEFAULT_USER_SPEECH_CONFIG = {
    "asr_provider": "browser",
    "asr_base_url": "https://api.siliconflow.cn/v1",
    "asr_api_key": "",
    "asr_model": "FunAudioLLM/SenseVoiceSmall",
    "dashscope_api_key": "",
    "dashscope_model": "paraformer-v2",
    "local_asr_url": "http://host.docker.internal:8001/v1/audio/transcriptions",
    "local_asr_model": "iic/SenseVoiceSmall",
    "tts_provider": "edge_tts",
    "tts_voice": "zh-CN-YunxiNeural",
    "tts_rate": "+0%",
    "auto_vad": True,
    "vad_silence_ms": 2000,
}
_USER_SPEECH_CONFIG_KEY = "_speech_config"


def resolve_user_speech_config(user, settings: Settings | None = None) -> dict:
    del settings
    preferences = user.preferences if isinstance(user.preferences, dict) else {}
    stored = preferences.get(_USER_SPEECH_CONFIG_KEY)
    config = dict(DEFAULT_USER_SPEECH_CONFIG)
    if isinstance(stored, dict):
        config.update({key: value for key, value in stored.items() if key in config})
    return config


def create_user_asr_provider(user, settings: Settings | None = None) -> SpeechProvider:
    settings = settings or get_settings()
    config = resolve_user_speech_config(user, settings)
    provider = config["asr_provider"]
    if provider == "openai_compatible":
        return OpenAICompatibleASRProvider(
            base_url=config["asr_base_url"],
            api_key=config["asr_api_key"],
            model=config["asr_model"],
        )
    if provider == "local_sensevoice":
        return LocalSenseVoiceASRProvider(
            endpoint_url=config["local_asr_url"],
            model=config["local_asr_model"],
        )
    if provider == "dashscope":
        api_key = config["dashscope_api_key"] or settings.dashscope_api_key.get_secret_value()
        return DashScopeFileSpeechProvider(
            api_key=api_key,
            model=config["dashscope_model"],
            api_base_url=settings.dashscope_asr_base_url,
        )
    return create_speech_provider(settings)


async def synthesize_edge_tts(
    text: str,
    *,
    voice: str = "zh-CN-YunxiNeural",
    rate: str = "+0%",
) -> bytes:
    try:
        import edge_tts
    except ImportError as error:
        raise RuntimeError("edge-tts is not installed") from error
    output = bytearray()
    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            output.extend(chunk.get("data", b""))
    if not output:
        raise RuntimeError("Edge-TTS returned no audio")
    return bytes(output)


class MockSpeechProvider:
    async def transcribe(
        self, audio: bytes, *, filename: str = "recording.wav"
    ) -> list[TranscriptSegment]:
        del audio, filename
        return [
            TranscriptSegment(
                start_seconds=0.0,
                end_seconds=2.4,
                speaker="interviewer",
                text="请先介绍一下你在这个项目中的主要工作。",
            ),
            TranscriptSegment(
                start_seconds=2.4,
                end_seconds=5.1,
                speaker="candidate",
                text="我负责核心接口设计和性能优化。",
            ),
        ]

    async def synthesize(self, text: str) -> bytes:
        buffer = BytesIO()
        frame_count = max(len(text), 1) * 800
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * frame_count)
        return buffer.getvalue()


class DashScopeFileSpeechProvider:
    """Async Paraformer file transcription with diarization and temporary OSS upload."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        api_base_url: str,
        http_client: httpx.AsyncClient | None = None,
        poll_interval: float = 1.0,
        max_poll_attempts: int = 600,
        request_timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("DASHSCOPE_API_KEY is required for DashScope speech recognition")
        if poll_interval < 0 or max_poll_attempts < 1:
            raise ValueError("invalid DashScope polling configuration")
        self._api_key = api_key
        self._model = model
        self._base_url = api_base_url.rstrip("/")
        self._http_client = http_client
        self._poll_interval = poll_interval
        self._max_poll_attempts = max_poll_attempts
        self._request_timeout = request_timeout

    @asynccontextmanager
    async def _client(self):
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self._request_timeout) as client:
            yield client

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    async def _upload_to_temporary_oss(
        self,
        client: httpx.AsyncClient,
        *,
        audio: bytes,
        filename: str,
    ) -> str:
        policy_response = await client.get(
            f"{self._base_url}/uploads",
            headers=self._auth_headers(),
            params={"action": "getPolicy", "model": self._model},
        )
        try:
            policy_response.raise_for_status()
            policy = policy_response.json()["data"]
            upload_dir = PurePosixPath(str(policy["upload_dir"]))
            if upload_dir.is_absolute() or any(
                part in {"", ".", ".."} for part in upload_dir.parts
            ):
                raise ValueError("invalid temporary upload directory")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError("DashScope upload policy request failed") from error

        extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
        safe_name = f"lockoffer-{uuid4().hex}{extension}"
        key = f"{upload_dir.as_posix()}/{safe_name}"
        fields = {
            "OSSAccessKeyId": (None, str(policy["oss_access_key_id"])),
            "Signature": (None, str(policy["signature"])),
            "policy": (None, str(policy["policy"])),
            "x-oss-object-acl": (None, str(policy["x_oss_object_acl"])),
            "x-oss-forbid-overwrite": (None, str(policy["x_oss_forbid_overwrite"])),
            "key": (None, key),
            "success_action_status": (None, "200"),
            "file": (safe_name, audio, "application/octet-stream"),
        }
        upload_host = urlparse(str(policy.get("upload_host", "")))
        if (
            upload_host.scheme != "https"
            or not upload_host.hostname
            or not upload_host.hostname.endswith(".aliyuncs.com")
        ):
            raise RuntimeError("DashScope upload policy returned an invalid host")
        try:
            upload_response = await client.post(str(policy["upload_host"]), files=fields)
            upload_response.raise_for_status()
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError("DashScope temporary audio upload failed") from error
        return f"oss://{key}"

    async def _fetch_transcription_url(
        self,
        client: httpx.AsyncClient,
        *,
        task_id: str,
    ) -> str:
        task_url = f"{self._base_url}/tasks/{quote(task_id, safe='')}"
        for attempt in range(self._max_poll_attempts):
            try:
                response = await client.post(task_url, headers=self._auth_headers())
                response.raise_for_status()
                output = response.json().get("output", {})
            except (httpx.HTTPError, ValueError) as error:
                raise RuntimeError("DashScope transcription status request failed") from error
            status = str(output.get("task_status", "")).upper()
            if status == "SUCCEEDED":
                results = output.get("results")
                if not isinstance(results, list) or not results:
                    raise RuntimeError("DashScope transcription returned no result")
                result = results[0]
                if str(result.get("subtask_status", "")).upper() != "SUCCEEDED":
                    raise RuntimeError("DashScope transcription failed")
                transcription_url = result.get("transcription_url")
                parsed = urlparse(str(transcription_url or ""))
                if (
                    parsed.scheme != "https"
                    or not parsed.hostname
                    or not parsed.hostname.endswith(".aliyuncs.com")
                ):
                    raise RuntimeError("DashScope transcription result URL is invalid")
                return str(transcription_url)
            if status not in {"PENDING", "RUNNING"}:
                raise RuntimeError("DashScope transcription failed")
            if attempt + 1 < self._max_poll_attempts:
                await asyncio.sleep(self._poll_interval)
        raise TimeoutError("DashScope transcription timed out")

    @staticmethod
    def _segments_from_result(payload: dict) -> list[TranscriptSegment]:
        segments: list[TranscriptSegment] = []
        for transcript in payload.get("transcripts", []):
            if not isinstance(transcript, dict):
                continue
            channel_id = transcript.get("channel_id", 0)
            for sentence in transcript.get("sentences", []):
                if not isinstance(sentence, dict):
                    continue
                text = str(sentence.get("text", "")).strip()
                try:
                    start_seconds = float(sentence["begin_time"]) / 1000
                    end_seconds = float(sentence["end_time"]) / 1000
                except (KeyError, TypeError, ValueError):
                    continue
                if not text or end_seconds < start_seconds:
                    continue
                speaker_id = sentence.get("speaker_id")
                speaker = (
                    f"speaker_{speaker_id}"
                    if speaker_id is not None
                    else f"channel_{channel_id}"
                )
                segments.append(
                    TranscriptSegment(
                        start_seconds=start_seconds,
                        end_seconds=end_seconds,
                        speaker=speaker,
                        text=text,
                    )
                )
        return sorted(segments, key=lambda item: (item.start_seconds, item.end_seconds))

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "recording.wav",
        content_type: str = "application/octet-stream",
    ) -> list[TranscriptSegment]:
        del content_type
        if not audio:
            raise ValueError("audio must not be empty")
        async with self._client() as client:
            file_url = await self._upload_to_temporary_oss(
                client,
                audio=audio,
                filename=filename,
            )
            headers = {
                **self._auth_headers(),
                "Content-Type": "application/json",
                "X-DashScope-Async": "enable",
                "X-DashScope-OssResourceResolve": "enable",
            }
            try:
                submit_response = await client.post(
                    f"{self._base_url}/services/audio/asr/transcription",
                    headers=headers,
                    json={
                        "model": self._model,
                        "input": {"file_urls": [file_url]},
                        "parameters": {
                            "diarization_enabled": True,
                            "speaker_count": 2,
                            "timestamp_alignment_enabled": True,
                            "language_hints": ["zh", "en"],
                        },
                    },
                )
                submit_response.raise_for_status()
                task_id = submit_response.json().get("output", {}).get("task_id")
            except (httpx.HTTPError, ValueError, AttributeError) as error:
                raise RuntimeError("DashScope transcription submission failed") from error
            if not isinstance(task_id, str) or not task_id:
                raise RuntimeError("DashScope transcription submission returned no task id")

            transcription_url = await self._fetch_transcription_url(client, task_id=task_id)
            try:
                result_response = await client.get(transcription_url)
                result_response.raise_for_status()
                payload = result_response.json()
            except (httpx.HTTPError, ValueError) as error:
                raise RuntimeError("DashScope transcription result download failed") from error
        segments = self._segments_from_result(payload)
        if not segments:
            raise RuntimeError("DashScope transcription returned no usable segments")
        return segments

    async def synthesize(self, text: str) -> bytes:
        del text
        raise NotImplementedError(
            "DashScope synthesis is not part of the file transcription provider"
        )


def create_speech_provider(settings: Settings | None = None) -> SpeechProvider:
    settings = settings or get_settings()
    if settings.speech_provider == "mock":
        return MockSpeechProvider()
    return DashScopeFileSpeechProvider(
        api_key=settings.dashscope_api_key.get_secret_value(),
        model=settings.asr_file_model,
        api_base_url=settings.dashscope_asr_base_url,
    )
