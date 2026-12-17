from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QuestionCandidate
from app.providers.question_search import WebQuestion

UNRATED_LIFETIME = timedelta(days=7)


async def save_candidates(
    db: AsyncSession,
    *,
    user_id: UUID,
    role_key: str,
    candidates: Sequence[WebQuestion],
    now: datetime,
) -> None:
    if not candidates:
        return
    # One row per conflict target, locked in the same order across overlapping fetches.
    distinct: dict[str, WebQuestion] = {}
    for candidate in candidates:
        distinct.setdefault(candidate.fingerprint, candidate)
    rows = [
        {
            "user_id": user_id,
            "role_key": role_key,
            "fingerprint": fingerprint,
            "question_text": item.question_text,
            "source_title": item.source_title,
            "source_url": item.source_url,
            "fetched_at": now,
        }
        for fingerprint, item in sorted(distinct.items())
    ]
    stmt = insert(QuestionCandidate).values(rows)
    # A late result must neither undo feedback nor replace a more recent citation.
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["user_id", "role_key", "fingerprint"],
            set_={
                "question_text": stmt.excluded.question_text,
                "source_title": stmt.excluded.source_title,
                "source_url": stmt.excluded.source_url,
                "fetched_at": stmt.excluded.fetched_at,
            },
            where=QuestionCandidate.fetched_at < stmt.excluded.fetched_at,
        )
    )


async def list_candidates(
    db: AsyncSession, *, user_id: UUID, role_key: str, now: datetime
) -> list[QuestionCandidate]:
    stmt = (
        select(QuestionCandidate)
        .where(
            QuestionCandidate.user_id == user_id,
            QuestionCandidate.role_key == role_key,
            or_(
                QuestionCandidate.feedback == "useful",
                and_(
                    QuestionCandidate.feedback.is_(None),
                    QuestionCandidate.fetched_at > now - UNRATED_LIFETIME,
                ),
            ),
        )
        .order_by(
            QuestionCandidate.feedback.asc().nulls_last(),
            QuestionCandidate.fetched_at.desc(),
            QuestionCandidate.fingerprint,
        )
        .limit(50)
        .execution_options(populate_existing=True)
    )
    return list(await db.scalars(stmt))


async def set_feedback(
    db: AsyncSession, *, user_id: UUID, candidate_id: UUID, feedback: str | None
) -> QuestionCandidate | None:
    return await db.scalar(
        update(QuestionCandidate)
        .where(QuestionCandidate.id == candidate_id, QuestionCandidate.user_id == user_id)
        .values(feedback=feedback)
        .returning(QuestionCandidate)
        .execution_options(populate_existing=True)
    )


async def last_fetch(db: AsyncSession, *, user_id: UUID, role_key: str) -> datetime | None:
    return await db.scalar(
        select(func.max(QuestionCandidate.fetched_at)).where(
            QuestionCandidate.user_id == user_id, QuestionCandidate.role_key == role_key
        )
    )
