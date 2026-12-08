from __future__ import annotations

import wave
from collections.abc import Sequence
from io import BytesIO
from typing import Protocol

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


def create_speech_provider(settings: Settings | None = None) -> SpeechProvider:
    settings = settings or get_settings()
    if settings.speech_provider == "mock":
        return MockSpeechProvider()
    raise NotImplementedError("DashScope speech integration is implemented with interview modules")
