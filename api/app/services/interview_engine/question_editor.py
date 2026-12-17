"""Operator-only review. The caller owns the transaction, including its final commit."""

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QuestionBankItem, QuestionCandidate, QuestionReview
from app.providers.embedding import EmbeddingProvider, create_embedding_provider
from app.providers.question_search import fingerprint, role_keyword
from app.schemas.question_review import (
    BankPublication,
    PracticePublication,
    Publication,
    ReviewRequest,
)
from app.services.interview_engine.question_bank import (
    indexed_bank_values,
    make_question_fingerprint,
)
from app.services.interview_engine.question_pool import pending_questions
from app.services.memory_engine.taxonomy import TAXONOMY


class ReviewConflict(ValueError):
    """A decision is stale, unsupported, or would duplicate existing content."""


async def _current(db: AsyncSession, request: ReviewRequest) -> dict:
    rows = await pending_questions(db, fingerprint=request.fingerprint)
    if not rows:
        raise ReviewConflict("不在待审队列，可能已处理或贡献人数不足")
    item = rows[0]
    if isinstance(request, Publication):
        if not item["can_publish"]:
            raise ReviewConflict("支持率不足三分之二，只能继续观察或拒绝")
        if item["incorrect"] and not request.reports_checked:
            raise ReviewConflict("存在有误报告，请核实后明确填写 reports_checked")
    return item


async def _prepare(request: BankPublication, provider: EmbeddingProvider | None) -> dict:
    topic = TAXONOMY[request.topic_key]
    fields = {
        "topic_key": topic.topic_key,
        "difficulty_level": request.difficulty_level,
        "question_text": request.question_text,
    }
    [item] = await indexed_bank_values(
        [
            {
                **fields,
                "fingerprint": make_question_fingerprint(**fields),
                "topic_label": topic.topic_label,
                "domain_group": topic.domain_group,
                "role_category": topic.role_category,
                "reference_outline": request.reference_outline,
                "rubric_json": [point.model_dump() for point in request.rubric],
                "source_type": "community_review",
            }
        ],
        provider or create_embedding_provider(),
    )
    return item


async def _check_duplicate(db: AsyncSession, original: str, published: str) -> None:
    previous = await db.scalar(
        select(QuestionReview.id)
        .where(
            (QuestionReview.fingerprint == published)
            | (QuestionReview.published_fingerprint == published)
        )
        .limit(1)
    )
    if previous is not None:
        raise ReviewConflict("与已审题目重复")
    # Legacy bank keys include topic and difficulty, and imports can supply their own
    # hashes. Compare canonical text across levels, including inactive questions.
    existing = await db.stream_scalars(select(QuestionBankItem.question_text))
    try:
        async for prompt in existing:
            if fingerprint(prompt) in {original, published}:
                raise ReviewConflict("候选或改写稿与已有题目重复")
    finally:
        await existing.close()


async def apply_review(
    db: AsyncSession,
    request: ReviewRequest,
    *,
    embedding_provider: EmbeddingProvider | None = None,
) -> QuestionReview:
    await _current(db, request)
    values = (
        await _prepare(request, embedding_provider)
        if isinstance(request, BankPublication)
        else None
    )

    async with db.begin_nested():
        # Serialize editorial decisions only. Ordinary searches and reads stay available.
        await db.execute(text("LOCK TABLE question_reviews IN SHARE ROW EXCLUSIVE MODE"))
        await db.execute(
            select(QuestionCandidate.id)
            .where(
                QuestionCandidate.fingerprint == request.fingerprint,
                QuestionCandidate.shared_at.is_not(None),
            )
            .order_by(QuestionCandidate.id)
            .with_for_update()
        )
        item = await _current(db, request)
        signals = {
            key: item[key]
            for key in ("votes", "useful", "incorrect", "irrelevant", "quality_score", "domains")
        }
        decision = QuestionReview(
            fingerprint=request.fingerprint,
            decision=request.decision,
            reason=request.reason,
            signals=signals,
        )
        if isinstance(request, Publication):
            signals["reports_checked"] = request.reports_checked
            decision.role_key = role_keyword(request.role_title).casefold()
            decision.published_fingerprint = fingerprint(request.question_text)
            await _check_duplicate(db, request.fingerprint, decision.published_fingerprint)
            if isinstance(request, PracticePublication):
                decision.practice_text = request.question_text
            else:
                assert values is not None
                decision.bank_question_id = await db.scalar(
                    insert(QuestionBankItem)
                    .values(**values, source_refs=item["domains"])
                    .on_conflict_do_nothing()
                    .returning(QuestionBankItem.id)
                )
                if decision.bank_question_id is None:
                    raise ReviewConflict("与已有正式题指纹重复")
        db.add(decision)
        await db.flush()
    return decision
