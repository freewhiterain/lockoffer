"""A live, operator-only projection. No shadow copies of personal answers or votes."""

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QuestionCandidate, QuestionReview

MIN_CONTRIBUTORS = 3


async def pending_questions(
    db: AsyncSession, *, fingerprint: str | None = None, limit: int = 30, offset: int = 0
) -> list[dict]:
    # The partial unique index enforces one shared vote per account even across roles.
    q, review = QuestionCandidate, QuestionReview
    votes = func.count()
    useful = func.count().filter(q.feedback == "useful")
    errors = func.count().filter(q.feedback == "incorrect")
    # Smooth small samples with one vote on each side. A reported error counts twice
    # against review priority. This is not an estimate of factual accuracy.
    quality = func.round(100 * (useful + 1) / (votes + errors + 2))
    domain = func.lower(func.substring(q.source_url, r"^https?://([^/?#:]+)"))
    stmt = (
        select(
            q.fingerprint,
            func.min(q.question_text).label("question_text"),
            func.array_agg(distinct(domain)).label("domains"),
            votes.label("votes"),
            useful.label("useful"),
            errors.label("incorrect"),
            (votes - useful - errors).label("irrelevant"),
            quality.label("quality_score"),
            (useful * 3 >= votes * 2).label("can_publish"),
        )
        .where(
            q.shared_at.is_not(None),
            ~select(review.id).where(review.fingerprint == q.fingerprint).exists(),
            ~select(review.id).where(review.published_fingerprint == q.fingerprint).exists(),
        )
        .group_by(q.fingerprint)
        .having(votes >= MIN_CONTRIBUTORS)
        .order_by(quality.desc(), votes.desc(), q.fingerprint)
        .limit(limit)
        .offset(offset)
    )
    if fingerprint is not None:
        stmt = stmt.where(q.fingerprint == fingerprint)
    rows = (await db.execute(stmt)).mappings()
    return [
        {
            **row,
            "quality_score": int(row["quality_score"]),
            "domains": sorted(host for host in row["domains"] if host)[:8],
        }
        for row in rows
    ]
