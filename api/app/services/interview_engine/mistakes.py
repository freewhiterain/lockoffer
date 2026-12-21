"""A private notebook projected directly from scored interview turns."""

from datetime import datetime
from typing import Any, Literal, get_args
from uuid import UUID

from sqlalchemy import and_, case, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models import InterviewSession, InterviewTurn
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine.review_signals import (
    REVIEW_THRESHOLD,
    scored_answer,
    scored_retry,
)
from app.services.memory_engine.taxonomy import TAXONOMY

MistakeStatus = Literal["pending", "needs_practice", "passed"]


def _next_action(turn: InterviewTurn, status: MistakeStatus) -> dict[str, Any] | None:
    if status == "passed":
        return None
    if status == "pending":
        return {"method": "POST", "path": f"/api/v1/interviews/turns/{turn.id}/retry/start"}

    # A completed retry cannot be submitted again. Only request a new session
    # for recognized topics; older recordings may lack a taxonomy match.
    topic = TAXONOMY.get(turn.topic_key)
    if not topic:
        return {"method": "GET", "path": f"/api/v1/interviews/sessions/{turn.session_id}"}
    body = InterviewSessionCreateBody(
        focus_topic_keys=[turn.topic_key],
        total_questions=1,
        interview_type="hr" if topic.role_category == "behavior" else "tech_1",
    )
    return {
        "method": "POST",
        "path": "/api/v1/interviews/sessions",
        "body": body.model_dump(mode="json", exclude_none=True),
    }


def _item(
    turn: InterviewTurn, kind: str, completed_at: datetime | None, status: MistakeStatus
) -> dict[str, Any]:
    topic = TAXONOMY.get(turn.topic_key)
    initial = turn.evaluation_json or {}
    current = initial.get("retry_evaluation") or initial
    improvements = current.get("improvements") or current.get("blindspots") or []
    return {
        "turn_id": turn.id,
        "session_id": turn.session_id,
        "session_kind": "mock_interview" if kind == "mock" else kind,
        "completed_at": completed_at,
        "topic_key": turn.topic_key,
        "topic_label": topic.topic_label if topic else turn.topic_key,
        "question_text": turn.question_text,
        "initial_score": turn.score,
        "used_fallback": initial.get("used_fallback"),
        "retry_score": turn.retry_score,
        "improvements": improvements[:6],
        "status": status,
        "action": _next_action(turn, status),
    }


async def list_mistakes(
    db: AsyncSession,
    *,
    user_id: UUID,
    status: MistakeStatus | None,
    topic_key: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    session, turn = InterviewSession, InterviewTurn
    state = case(
        (and_(turn.retry_answer_text.is_(None), turn.retry_score.is_(None)), "pending"),
        (and_(scored_retry(), turn.retry_score >= REVIEW_THRESHOLD), "passed"),
        else_="needs_practice",
    )
    eligible = (
        select(
            turn.id,
            turn.session_id,
            turn.turn_index,
            session.completed_at,
            session.session_kind,
            state.label("status"),
        )
        .join(session, session.id == turn.session_id)
        .where(scored_answer(user_id), turn.score < REVIEW_THRESHOLD)
    )
    if topic_key:
        eligible = eligible.where(turn.topic_key == topic_key)

    # A single snapshot keeps tab counts and page contents consistent during
    # retries. The left join preserves counts even beyond the last page.
    entries = eligible.cte("entries")
    keys = get_args(MistakeStatus)
    counts = select(
        *(func.count().filter(entries.c.status == key).label(key) for key in keys)
    ).subquery()

    def order(cols):
        return cols.completed_at.desc().nullslast(), cols.session_id, cols.turn_index, cols.id

    selected = select(entries)
    if status:
        selected = selected.where(entries.c.status == status)
    batch = (
        selected.order_by(*order(entries.c))
        .offset((page - 1) * page_size)
        .limit(page_size)
        .subquery()
    )
    rows = (
        await db.execute(
            select(counts, batch.c.session_kind, batch.c.completed_at, batch.c.status, turn)
            .select_from(counts)
            .outerjoin(batch, true())
            .outerjoin(turn, turn.id == batch.c.id)
            .options(
                load_only(
                    turn.id,
                    turn.session_id,
                    turn.topic_key,
                    turn.question_text,
                    turn.score,
                    turn.evaluation_json,
                    turn.retry_score,
                )
            )
            .order_by(*order(batch.c))
        )
    ).all()
    totals = {key: rows[0]._mapping[key] for key in keys}
    return {
        "page": page,
        "page_size": page_size,
        "counts": totals,
        "total": totals[status] if status else sum(totals.values()),
        "items": [
            _item(row.InterviewTurn, row.session_kind, row.completed_at, row.status)
            for row in rows
            if row.InterviewTurn is not None
        ],
    }
