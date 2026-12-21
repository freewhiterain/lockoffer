"""One evidence policy for the initial interview and subsequent retries."""

import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import BackgroundTasks
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSession, InterviewTurn, MemorySource
from app.services.interview_engine.story_clarity import clarity_pair, verified_clarity
from app.services.memory_engine.quotes import verify_quote
from app.services.memory_engine.source import upsert_source
from app.services.memory_recalculation import request_memory_recalculation


def memory_quote(answer: str) -> str | None:
    candidates = [
        part.strip() for part in re.split(r'["\\\r\n\t]+', answer) if len(part.strip()) >= 4
    ]
    quote = max(candidates, key=len)[:1200] if candidates else None
    return quote if quote and verify_quote(quote, answer) else None


def _answered(turn: InterviewTurn) -> bool:
    return bool(turn.answer_text) and not (turn.evaluation_json or {}).get("skipped")


def _initial_quote(turn: InterviewTurn) -> str | None:
    grade = turn.evaluation_json or {}
    if not _answered(turn) or grade.get("provisional"):
        return None
    answer = turn.answer_text or ""
    quote = grade.get("evidence_quote")
    # Recheck the stored report excerpt before rebuilding memory on a later retry.
    # Legacy grades stored a prefix of the transcript or no excerpt at all.
    if (turn.score or 0) >= 75 and isinstance(quote, str) and len(quote) <= 120 and quote in answer:
        if excerpt := memory_quote(quote):
            return excerpt
    return memory_quote(answer)


def provisional_retry(turn: InterviewTurn) -> bool:
    grade = turn.evaluation_json or {}
    if grade.get("skipped"):
        return True
    if not grade.get("provisional"):
        return False
    # An exact re-submission preserves the original interim grade, even
    # when that grade was supplied by the model and not by a local rule.
    retry = grade.get("retry_evaluation") or {}
    return (retry.get("same_scale") or {}).get("method") != "model"


def _clarity_evidence(turn: InterviewTurn) -> dict[str, list[dict]]:
    grades = (turn.evaluation_json or {}).get("followup_clarity")
    followups = turn.followups_json or []
    if not grades or len(followups) < 2 or not all(isinstance(f, dict) for f in followups):
        return {}
    answers = [f.get("answer") for f in followups]
    if not all(isinstance(answer, str) and answer for answer in answers):
        return {}
    suffix = "".join("\n" + text for text in answers)
    full = turn.answer_text or ""
    if not full.endswith(suffix):
        return {}
    verified = verified_clarity(
        grades,
        replies=[full.removesuffix(suffix), *answers],
        questions=[f.get("question") for f in followups],
    )
    return clarity_pair(verified, count=len(followups))


def _turn_observations(turn: InterviewTurn, weight: float) -> list[dict[str, Any]]:
    initial = _initial_quote(turn)
    retry = None
    if turn.retry_score is not None and not provisional_retry(turn):
        retry = memory_quote(turn.retry_answer_text or "")
    common = {
        "turn_index": turn.turn_index,
        "topic_key": turn.topic_key,
        "observation_type": "answer_eval",
        "difficulty_level": turn.difficulty_level,
    }
    observations = []
    if initial:
        observations.append(
            {
                **common,
                "attempt": "initial",
                **_clarity_evidence(turn),
                "score_normalized": (turn.score or 0) / 100,
                # Only split evidence with a retry that can itself be verified.
                "weight_fraction": weight / 2 if retry else weight,
                "quote": initial,
            }
        )
    if retry and turn.retry_score is not None:
        evidence = {
            **common,
            "attempt": "retry",
            "score_normalized": turn.retry_score / 100,
            "weight_fraction": weight / 2,
            "quote": retry,
        }
        if submitted_at := (turn.evaluation_json or {}).get("retry_submitted_at"):
            evidence["retry_submitted_at"] = submitted_at
        observations.append(evidence)
    return observations


async def persist_mock_interview_memory(
    db: AsyncSession,
    *,
    session: InterviewSession,
    turns: list[InterviewTurn],
    user_id: UUID,
    background_tasks: BackgroundTasks,
    original_at: datetime | None = None,
) -> UUID | None:
    if (session.report_json or {}).get("is_demo"):
        return None
    weight = 1 / max(1, sum(_answered(turn) for turn in turns))
    observations = [item for turn in turns for item in _turn_observations(turn, weight)]
    if not observations:
        return None
    retry_scores = [
        {"turn_id": str(turn.id), "initial_score": turn.score, "retry_score": turn.retry_score}
        for turn in turns
        if turn.retry_answer_text and turn.retry_score is not None and not provisional_retry(turn)
    ]
    previous = await db.scalar(
        select(func.max(MemorySource.version)).where(
            MemorySource.user_id == user_id,
            MemorySource.source_type == "mock_interview",
            MemorySource.ref_id == session.id,
        )
    )
    version = (previous or 0) + 1
    content_text = json.dumps(
        {
            "observations": observations,
            "session_id": str(session.id),
            "retry_scores": retry_scores,
        },
        ensure_ascii=False,
    )
    await upsert_source(
        db,
        user_id=user_id,
        source_type="mock_interview",
        ref_id=session.id,
        version=version,
        occurred_at=original_at or session.completed_at or datetime.now(UTC),
        content_text=content_text,
    )
    job = await request_memory_recalculation(db, user_id, background_tasks=background_tasks)
    return job.id
