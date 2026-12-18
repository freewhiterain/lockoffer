"""One answer per message for the original interview voice socket."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import InterviewSession, InterviewTurn
from app.providers.speech import FileTranscriber, MockSpeechProvider, TranscriptSegment


@dataclass(frozen=True)
class VoiceStep:
    turn_id: UUID
    followup_index: int

    @classmethod
    def after_submission(cls, result: dict[str, Any]) -> VoiceStep | None:
        current = result["current_turn_id"]
        if current is None:
            return None
        step = result["followup_index"] if result["event"] == "followup" else 0
        return cls(UUID(str(current)), step)


async def first_voice_step(db: AsyncSession, session: InterviewSession) -> VoiceStep | None:
    """Pin the prompt at connection time, before audio or any concurrent submissions."""
    if not session.is_mock or session.status != "active":
        return None
    statement = (
        select(InterviewTurn.id, func.jsonb_array_length(InterviewTurn.followups_json))
        .where(InterviewTurn.session_id == session.id, InterviewTurn.evaluation_json.is_(None))
        .order_by(InterviewTurn.turn_index)
        .limit(1)
    )
    row = (await db.execute(statement)).first()
    return VoiceStep(*row) if row else None


def _candidate_segments(segments: Sequence[TranscriptSegment]) -> list[TranscriptSegment]:
    spoken = [s for s in segments if s.text.strip()]
    candidates = [s for s in spoken if s.speaker == "candidate"]
    if candidates:
        return candidates
    # A single microphone can have a numbered label with no semantic role.
    # Multiple labels require speaker assignment in the recording review pipeline.
    labels = {s.speaker for s in spoken}
    if len(labels) == 1 and re.fullmatch(r"(?:speaker|channel)_[0-9]+", spoken[0].speaker):
        return spoken
    return []


@dataclass(frozen=True)
class VoiceAnswer:
    text: str
    audio_seconds: int | None = None
    demo: bool = False

    def __post_init__(self) -> None:
        if not self.text:
            raise APIError(422, 42201, "没有识别到有效回答")
        if len(self.text) > 10000:
            raise APIError(422, 42201, "单次回答不能超过 10000 字")
        if re.search(r"[\x00\ud800-\udfff]", self.text):
            raise APIError(400, 40001, "语音消息格式无效")

    @classmethod
    async def transcribe(cls, audio: bytes, provider: FileTranscriber) -> VoiceAnswer:
        try:
            segments = await provider.transcribe(audio, filename="voice-turn.wav")
            spoken = _candidate_segments(segments)
        except Exception as exc:
            raise APIError(503, 50302, "语音识别暂不可用，请重试或输入文字") from exc
        demo = isinstance(provider, MockSpeechProvider)
        duration = None
        if spoken and not demo and all(s.end_seconds > s.start_seconds for s in spoken):
            seconds = sum(s.end_seconds - s.start_seconds for s in spoken)
            if isfinite(seconds):
                duration = max(1, round(seconds))
        return cls(" ".join(s.text.strip() for s in spoken), duration, demo)
