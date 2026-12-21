from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import QuestionCandidate, QuestionReview, User
from app.providers.question_search import WebQuestion
from app.schemas.question_search import Feedback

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
                # Consent covers the displayed excerpt and its source only.
                **{
                    name: case(
                        (
                            QuestionCandidate.shared_at.is_not(None),
                            getattr(QuestionCandidate, name),
                        ),
                        else_=getattr(stmt.excluded, name),
                    )
                    for name in ("question_text", "source_title", "source_url")
                },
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
        .values(
            feedback=feedback,
            shared_at=case(
                (
                    QuestionCandidate.feedback.is_not_distinct_from(feedback),
                    QuestionCandidate.shared_at,
                ),
                else_=None,
            ),
        )
        .returning(QuestionCandidate)
        .execution_options(populate_existing=True)
    )


@dataclass(frozen=True)
class DisplayedVote:
    question: str
    url: str
    feedback: str | None


def _require_current_vote(row: QuestionCandidate, displayed: DisplayedVote | None) -> None:
    if row.feedback is None:
        raise APIError(409, 40901, "请先评价这道联网候选题")
    if displayed is None:
        raise APIError(400, 40001, "请核对题目、来源和评价后再贡献")
    if displayed != DisplayedVote(row.question_text, row.source_url, row.feedback):
        raise APIError(409, 40901, "题目、来源或评价已变化，请重新查题并确认评价")


async def set_contribution(
    db: AsyncSession,
    *,
    user_id: UUID,
    candidate_id: UUID,
    enabled: bool,
    displayed: DisplayedVote | None = None,
) -> QuestionCandidate:
    """The latest explicit opt-in for this text replaces any vote under another role."""
    if enabled:
        # Editors lock reviews before the shared candidates. New votes are still
        # private, so their rows alone cannot fence publication. Take locks in
        # the same order. Other contributors and ordinary readers remain concurrent.
        await db.execute(text("LOCK TABLE question_reviews IN ROW EXCLUSIVE MODE"))
    # Serialize changes across roles for one account. Never accept client-supplied text.
    email = await db.scalar(select(User.email).where(User.id == user_id).with_for_update())
    if enabled and email == "demo@lockoffer.ai":
        raise APIError(403, 40301, "演示账号不能贡献反馈")
    candidate = QuestionCandidate
    row = await db.scalar(
        select(candidate)
        .where(candidate.user_id == user_id, candidate.id == candidate_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise APIError(404, 40401, "候选题不存在")
    if enabled:
        _require_current_vote(row, displayed)
        reviewed = await db.scalar(
            select(QuestionReview.id)
            .where(
                or_(
                    QuestionReview.fingerprint == row.fingerprint,
                    QuestionReview.published_fingerprint == row.fingerprint,
                )
            )
            .limit(1)
        )
        if reviewed:
            raise APIError(409, 40901, "这道题已完成审核，无需再贡献，个人评价仍然保留")
    if not enabled or row.shared_at is None:
        # Revocation covers the same text even if another role superseded this vote.
        await db.execute(
            update(candidate)
            .where(
                candidate.user_id == user_id,
                candidate.fingerprint == row.fingerprint,
                candidate.shared_at.is_not(None),
            )
            .values(shared_at=None)
        )
        if enabled:
            row.shared_at = await db.scalar(select(func.clock_timestamp()))
        else:
            row.shared_at = None
    await db.flush()
    return row


async def personal_inventory(
    db: AsyncSession,
    *,
    user_id: UUID,
    feedback: Feedback | None,
    shared_only: bool,
    page: int,
    page_size: int,
) -> dict:
    """Unlike discovery, include hidden votes so the owner can undo them later."""
    q = QuestionCandidate
    filters = [
        q.user_id == user_id,
        or_(q.feedback.is_not(None), q.fetched_at > datetime.now(UTC) - UNRATED_LIFETIME),
    ]
    if shared_only:
        filters.append(q.shared_at.is_not(None))
    if feedback:
        filters.append(q.feedback == feedback)
    total = await db.scalar(select(func.count(q.id)).where(*filters))
    rows = await db.scalars(
        select(q)
        .where(*filters)
        .order_by(q.fetched_at.desc(), q.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [
            {
                "source_id": row.id,
                "role_key": row.role_key,
                "question_text": row.question_text,
                "title": row.source_title,
                "url": row.source_url,
                "fetched_at": row.fetched_at,
                "last_drawn_at": row.last_drawn_at,
                "feedback": row.feedback,
                "shared": row.shared_at is not None,
            }
            for row in rows
        ],
    }


async def last_fetch(db: AsyncSession, *, user_id: UUID, role_key: str) -> datetime | None:
    return await db.scalar(
        select(func.max(QuestionCandidate.fetched_at)).where(
            QuestionCandidate.user_id == user_id, QuestionCandidate.role_key == role_key
        )
    )


async def draw_useful(
    db: AsyncSession, *, user_id: UUID, role_key: str | None
) -> tuple[QuestionCandidate | None, int]:
    """Rotate unseen then least recently drawn items without creating a graded turn."""
    item = QuestionCandidate
    scope = [item.user_id == user_id, item.feedback == "useful"]
    if role_key is not None:
        scope.append(item.role_key == role_key)
    # A person may save the same excerpt for several roles. Rank each distinct
    # prompt by the latest draw in scope and lock only its stable representative.
    ranked = (
        select(
            item.id,
            func.row_number().over(partition_by=item.fingerprint, order_by=item.id).label("rank"),
            func.max(item.last_drawn_at).over(partition_by=item.fingerprint).label("last_seen"),
        )
        .where(*scope)
        .subquery()
    )
    selected = (
        select(item.id)
        .join(ranked, ranked.c.id == item.id)
        .where(*scope, ranked.c.rank == 1)
        .order_by(ranked.c.last_seen.asc().nulls_first(), func.random())
        .limit(1)
        .with_for_update(of=item, skip_locked=True)
        .scalar_subquery()
    )
    # Short-lived row lock until the caller also persists the chat reply.
    row = await db.scalar(
        update(item)
        .where(item.id == selected)
        .values(last_drawn_at=func.clock_timestamp())
        .returning(item)
        .execution_options(populate_existing=True)
    )
    count = await db.scalar(select(func.count(item.fingerprint.distinct())).where(*scope))
    return row, count or 0
