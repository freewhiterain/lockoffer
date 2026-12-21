from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSession, InterviewTurn, KnowledgeState, MemorySource, User
from app.providers.llm import LLMProvider, create_llm_provider
from app.providers.speech import (
    FileTranscriber,
    MockSpeechProvider,
    TranscriptSegment,
    create_speech_provider,
    create_user_asr_provider,
    resolve_user_speech_config,
)
from app.providers.storage import StorageProvider, create_storage_provider
from app.schemas.reviews import (
    AudioReviewReport,
    AudioReviewTurnReport,
    GeneralAbilities,
    MemoryUpdate,
    SpeechStats,
    TopicRadarItem,
)
from app.services.interview_engine.audio_assessment import (
    assess_recording,
    memory_evidence,
    word_count,
)
from app.services.interview_engine.audio_files import (
    probe_duration_seconds,
    read_audio,
)
from app.services.interview_engine.reporting import ABILITY_DIMENSIONS, compare_sessions
from app.services.interview_engine.transcript import Recording, resolve_transcript
from app.services.memory_engine.current import current_states
from app.services.memory_engine.gate import STATUS_LABELS
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.source import upsert_source
from app.services.memory_engine.taxonomy import TAXONOMY

ProgressCallback = Callable[[int], Awaitable[None]]


def _transcript_text(segments: Sequence[TranscriptSegment]) -> str:
    return "\n".join(segment.text.strip() for segment in segments if segment.text.strip())


def _verdict(score: int, weak_count: int) -> tuple[str, str]:
    if score >= 80:
        return "strong", "回答表现稳定，可继续打磨细节与岗位匹配度"
    if score >= 65:
        return "borderline", f"有希望通过，但有 {weak_count} 处考点需要补强"
    return "needs_focus", "建议优先补强失分考点并准备项目证据"


async def _recording_speech_provider(db: AsyncSession, user_id: UUID) -> FileTranscriber:
    user = await db.get(User, user_id)
    config = resolve_user_speech_config(user) if user is not None else {}
    if config.get("asr_provider") in {"openai_compatible", "dashscope", "local_sensevoice"}:
        return create_user_asr_provider(user)
    return create_speech_provider()


async def _transcribe(
    audio: bytes, extension: str, speech_provider: FileTranscriber
) -> list[TranscriptSegment]:
    raw_segments = await speech_provider.transcribe(audio, filename=f"recording{extension}")
    parsed = [TranscriptSegment.model_validate(item) for item in raw_segments]
    segments = sorted(
        [item for item in parsed if item.text.strip() and item.end_seconds >= item.start_seconds],
        key=lambda item: (item.start_seconds, item.end_seconds),
    )
    if not segments:
        raise ValueError("audio transcription returned no usable transcript")
    return segments


def _speaking_rate(candidate_segments: Sequence[TranscriptSegment]) -> int | None:
    speaking_seconds = 0.0
    previous_end = 0.0
    for segment in candidate_segments:
        if segment.start_seconds < previous_end or segment.end_seconds <= segment.start_seconds:
            return None
        speaking_seconds += segment.end_seconds - segment.start_seconds
        previous_end = segment.end_seconds
    spoken_words = word_count(_transcript_text(candidate_segments))
    if speaking_seconds <= 0 or not spoken_words:
        return None
    return max(1, round(spoken_words * 60 / speaking_seconds))


def _apply_scores(
    turns: Sequence[InterviewTurn], scores: Sequence[AudioReviewTurnReport]
) -> list[TopicRadarItem]:
    radar = []
    for row, item in zip(turns, scores, strict=True):
        row.topic_key = item.topic_key
        row.score = item.score
        evaluation = item.model_dump(
            exclude={"turn_index", "topic_label", "question_text", "followups", "answer_text"}
        )
        if item.followup_clarity:
            evaluation["followup_clarity"] = [grade.model_dump() for grade in item.followup_clarity]
        row.evaluation_json = evaluation
        radar.append(
            TopicRadarItem(
                turn_index=item.turn_index,
                topic_key=item.topic_key,
                topic_label=item.topic_label,
                score=item.score,
                passed=item.score >= 65,
            )
        )
    return radar


async def _update_memory(
    db: AsyncSession,
    session: InterviewSession,
    segments: list[TranscriptSegment],
    memory_observations: list[dict[str, Any]],
) -> list[MemoryUpdate]:
    user_id = session.user_id
    updated_topics = sorted({item["topic_key"] for item in memory_observations})
    # Hold time fixed so forgetting is not reported as an effect of this interview.
    now = datetime.now(UTC)
    before_states = {
        state.topic_key: state.status
        for state in await current_states(db, user_id=user_id, as_of=now)
    }
    content_text = json.dumps(
        {
            "observations": memory_observations,
            "session_id": str(session.id),
            "transcript_hash": sha256(_transcript_text(segments).encode("utf-8")).hexdigest(),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    previous = await db.scalar(
        select(MemorySource)
        .where(
            MemorySource.user_id == user_id,
            MemorySource.source_type == "real_interview",
            MemorySource.ref_id == session.id,
        )
        .order_by(MemorySource.version.desc())
        .limit(1)
    )
    occurred_at = session.created_at or now
    version = 1
    if previous:
        changed = previous.content_text != content_text or previous.occurred_at != occurred_at
        version = previous.version + int(changed)
    await upsert_source(
        db,
        user_id=user_id,
        source_type="real_interview",
        ref_id=session.id,
        version=version,
        occurred_at=occurred_at,
        content_text=content_text,
    )
    await recompute_user_memory(db, user_id=user_id, as_of=now)
    states = select(KnowledgeState.topic_key, KnowledgeState.status).where(
        KnowledgeState.user_id == user_id, KnowledgeState.topic_key.in_(updated_topics)
    )
    after_states = dict((await db.execute(states)).all())
    memory_updates = []
    for topic_key in updated_topics:
        before_status = before_states.get(topic_key, "unassessed")
        after_status = after_states.get(topic_key)
        if after_status is None:
            continue
        before_label = STATUS_LABELS.get(before_status, before_status)
        after_label = STATUS_LABELS.get(after_status, after_status)
        delta = (
            f"从「{before_label}」调整为「{after_label}」"
            if before_status != after_status
            else f"新增真实面试证据，状态保持「{after_label}」"
        )
        memory_updates.append(
            MemoryUpdate(
                topic_key=topic_key,
                topic_label=TAXONOMY[topic_key].topic_label,
                before=before_status,
                after=after_status,
                delta_text=delta,
            )
        )

    return memory_updates


async def _read_recording(
    db: AsyncSession,
    session: InterviewSession,
    storage: StorageProvider | None,
    speech_provider: FileTranscriber | None,
    progress: ProgressCallback,
) -> Recording:
    storage = storage or create_storage_provider()
    provider = speech_provider or await _recording_speech_provider(db, session.user_id)
    extension, audio = await read_audio(storage, session.audio_file_url or "")
    duration = await probe_duration_seconds(audio)
    await progress(15)
    segments = await _transcribe(audio, extension, provider)
    return Recording(
        segments=segments,
        duration=duration or max(1.0, max(item.end_seconds for item in segments)),
        is_demo=isinstance(provider, MockSpeechProvider),
    )


async def process_audio_review(
    db: AsyncSession,
    *,
    session_id: UUID,
    user_id: UUID,
    storage: StorageProvider | None = None,
    speech_provider: FileTranscriber | None = None,
    llm_provider: LLMProvider | None = None,
    progress_callback: ProgressCallback | None = None,
    recording: Recording | None = None,
    checkpoint: Callable[[Recording], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    async def report_progress(percent: int) -> None:
        if progress_callback is not None:
            await progress_callback(percent)

    session = await db.scalar(
        select(InterviewSession).where(
            InterviewSession.id == session_id,
            InterviewSession.user_id == user_id,
            InterviewSession.session_kind == "real_audio_review",
        )
    )
    if session is None or not session.audio_file_url:
        raise ValueError("audio review session is unavailable")
    if session.status == "completed" and isinstance(session.report_json, dict):
        await report_progress(100)
        return {"session_id": str(session.id), "report": session.report_json}

    if recording is None:
        recording = await _read_recording(db, session, storage, speech_provider, report_progress)
        if checkpoint is not None:
            await checkpoint(recording)
    segments, duration, is_demo = recording.segments, recording.duration, recording.is_demo
    llm_provider = llm_provider or create_llm_provider()
    await report_progress(45)

    transcript = await resolve_transcript(recording, llm_provider)
    words_per_minute = None if is_demo else _speaking_rate(transcript.candidate_segments)
    await db.execute(InterviewTurn.__table__.delete().where(InterviewTurn.session_id == session.id))
    turns: list[InterviewTurn] = []
    for index, turn in enumerate(transcript.turns, start=1):
        row = InterviewTurn(
            session_id=session.id,
            turn_index=index,
            quota_type="real_audio",
            topic_key="unclassified",
            difficulty_level=2,
            question_text=turn["question_text"],
            followups_json=[
                {"question": question, "answer": reply}
                for question, reply in zip(turn["followups"], turn["replies"][1:], strict=True)
            ],
            answer_text="\n".join(turn["replies"]),
            # The duration belongs to the recording, not to each individual answer.
            audio_duration_sec=None,
        )
        db.add(row)
        turns.append(row)
    await db.flush()
    await report_progress(70)

    report_turns, ability_scores = await assess_recording(
        transcript.turns, llm_provider, is_demo=is_demo
    )
    radar = _apply_scores(turns, report_turns)
    memory_observations = memory_evidence(report_turns)

    estimated = sum(item.used_fallback for item in report_turns)
    session.total_score = round(sum(item.score for item in report_turns) / len(report_turns))
    session.verdict, verdict_label = _verdict(
        session.total_score,
        sum(not item.passed for item in radar),
    )
    if estimated:
        verdict_label = f"有 {estimated} 题未能核实评分，综合分仅供参考，这些题不会写入能力记忆。"
    await report_progress(88)

    memory_updates = []
    if memory_observations and not is_demo:
        memory_updates = await _update_memory(db, session, segments, memory_observations)

    session.completed_at = datetime.now(UTC)
    history = await compare_sessions(db, session, is_demo=is_demo, audio_estimate=bool(estimated))
    report = AudioReviewReport(
        overall_score=session.total_score,
        previous_score=history.previous_score,
        comparable_sessions=history.prior_count,
        is_demo=is_demo,
        verdict=session.verdict,
        verdict_label=verdict_label,
        speech_stats=SpeechStats(
            duration_min=None if is_demo else round(duration / 60, 1),
            unavailable_reason=(
                "演示转写不计算语速"
                if is_demo
                else "拆分后的片段没有独立时间戳，无法准确计算语速"
                if recording.confirmed and any(item.end is not None for item in recording.confirmed)
                else "无法核实候选人身份或有效语音时长"
                if words_per_minute is None
                else None
            ),
            words_per_min=words_per_minute,
            followup_count=sum(len(item.followups) for item in report_turns),
        ),
        topic_radar=radar,
        general_abilities=GeneralAbilities(
            dimensions=list(ABILITY_DIMENSIONS),
            current=ability_scores or [None] * len(ABILITY_DIMENSIONS),
            historical_avg=history.historical_avg,
            method="audio_assessment" if ability_scores else "unavailable",
            evidence_turns={
                label: [item.turn_index for item in report_turns if item.quote_verified]
                for label in ABILITY_DIMENSIONS
            }
            if ability_scores
            else {},
        ),
        mastery_trend=history.trend,
        memory_updates=memory_updates,
        turns=report_turns,
    )
    report_data = report.model_dump(mode="json")
    session.report_json = report_data
    session.status = "completed"
    # Store the final metadata in a fresh JSON object so the ORM detects the change.
    metadata = dict(session.blueprint_json) if isinstance(session.blueprint_json, dict) else {}
    metadata["audio_meta"] = {
        "duration_seconds": duration,
        "transcript_segments": len(segments),
        "candidate_words_per_min": words_per_minute,
    }
    session.blueprint_json = metadata
    await db.flush()
    await report_progress(100)
    return {"session_id": str(session.id), "report": report_data}
