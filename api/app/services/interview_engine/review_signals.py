"""Read valid attempts without rewriting the original interview report."""

from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import DateTime, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSession, InterviewTurn, MemoryIssue
from app.services.interview_engine.reporting import (
    comparable_practice_score,
    estimated_recording,
    practice_attempted,
)
from app.services.memory_engine.taxonomy import TAXONOMY

REVIEW_THRESHOLD = 75


async def open_memory_issues(
    db: AsyncSession, user_id: UUID, *, limit: int = 5
) -> list[MemoryIssue]:
    rows = await db.scalars(
        select(MemoryIssue)
        .where(
            MemoryIssue.user_id == user_id,
            MemoryIssue.status.in_(("open", "recurred")),
        )
        .order_by(
            case({"critical": 0, "high": 1, "medium": 2}, value=MemoryIssue.severity, else_=3),
            MemoryIssue.updated_at.desc(),
            MemoryIssue.id,
        )
        .limit(limit)
    )
    return list(rows)


def scored_answer(user_id: UUID):
    """The notebook, chat and recommendations use the same evidence policy."""
    session, turn = InterviewSession, InterviewTurn
    demo = session.report_json["is_demo"].as_boolean()
    return and_(
        session.user_id == user_id,
        session.status == "completed",
        turn.score.between(0, 100),
        turn.answer_text.regexp_match(r"\S"),
        turn.evaluation_json["skipped"].as_boolean().is_not(True),
        turn.evaluation_json["provisional"].as_boolean().is_not(True),
        session.blueprint_json["demo_transcript"].as_boolean().is_not(True),
        or_(
            and_(
                session.session_kind.in_(("mock", "mock_interview")),
                demo.is_not(True),
                practice_attempted(),
            ),
            # Audio fallback scores use word count alone.
            and_(
                session.session_kind == "real_audio_review",
                demo.is_(False),
                turn.evaluation_json["used_fallback"].as_boolean().is_(False),
            ),
        ),
    )


def scored_retry():
    turn = InterviewTurn
    return and_(
        turn.retry_score.between(0, 100),
        turn.retry_answer_text.regexp_match(r"\S"),
    )


def _attempts(user_id: UUID, application_id: UUID | None, topics: set[str] | None):
    session, turn = InterviewSession, InterviewTurn
    retry = scored_retry()
    score = case((retry, turn.retry_score), else_=turn.score)
    # Only server-written ISO timestamps can advance a retry. Legacy rows may
    # have a score but no usable date. Do not move those ahead of newer answers.
    raw = turn.evaluation_json["retry_submitted_at"].astext
    retry_at = case(
        (
            and_(retry, func.pg_input_is_valid(raw, "timestamptz")),
            raw.cast(DateTime(timezone=True)),
        )
    )
    now = datetime.now(UTC)
    assessed = case(
        (retry_at.between(session.completed_at, now), retry_at), else_=session.completed_at
    )
    scope = TAXONOMY.keys() if topics is None else TAXONOMY.keys() & topics
    statement = (
        select(
            turn.topic_key,
            turn.turn_index,
            turn.session_id,
            session.completed_at,
            score.label("score"),
            assessed.label("assessed_at"),
        )
        .join(session, session.id == turn.session_id)
        .where(
            scored_answer(user_id),
            turn.topic_key.in_(scope),
            assessed.between(now - timedelta(days=180), now),
        )
    )
    if application_id is not None:
        statement = statement.where(session.application_id == application_id)
    return statement.cte()


def _misses(attempts):
    # Pick the last result *before* checking the threshold so a subsequent pass
    # retires an old miss. In one session the later turn wins a timestamp tie.
    a = attempts.c
    rank = func.row_number().over(
        partition_by=a.topic_key,
        order_by=(a.assessed_at.desc(), a.session_id, a.turn_index.desc()),
    )
    ranked = select(attempts, rank.label("recency")).subquery()
    return select(ranked).where(ranked.c.recency == 1, ranked.c.score < REVIEW_THRESHOLD).subquery()


class TopicMiss(NamedTuple):
    topic_key: str
    score: int


async def recent_misses(
    db: AsyncSession,
    *,
    user_id: UUID,
    application_id: UUID | None = None,
    relevant: set[str] | None = None,
    limit: int = 20,
) -> list[TopicMiss]:
    m = _misses(_attempts(user_id, application_id, relevant)).c
    rows = await db.execute(
        select(m.topic_key, m.score)
        .order_by(m.assessed_at.desc(), m.score, m.turn_index, m.topic_key)
        .limit(limit)
    )
    return [TopicMiss(*row) for row in rows]


async def latest_interview(db: AsyncSession, user_id: UUID) -> dict | None:
    attempts = _attempts(user_id, None, None)
    a = attempts.c
    session = InterviewSession
    # Mixed sessions still contribute verified answers to the review queue.
    # Only the chat's aggregate score requires an entirely verified report.
    verified_total = case(
        (session.session_kind.in_(("mock", "mock_interview")), comparable_practice_score()),
        else_=~estimated_recording(),
    )
    latest = (
        select(a.session_id, session.total_score)
        .join(session, session.id == a.session_id)
        .where(session.total_score.between(0, 100), verified_total)
        .order_by(a.completed_at.desc(), a.session_id)
        .limit(1)
        .subquery()
    )
    misses = _misses(attempts)
    # Keep the original total even when a retry has resolved every weak topic.
    rows = (
        await db.execute(
            select(latest.c.total_score, misses.c.topic_key)
            .outerjoin(misses, misses.c.session_id == latest.c.session_id)
            .order_by(misses.c.score, misses.c.turn_index, misses.c.topic_key)
            .limit(3)
        )
    ).all()
    if not rows:
        return None
    return {
        "total_score": rows[0].total_score,
        "weak_topics": [row.topic_key for row in rows if row.topic_key],
    }
