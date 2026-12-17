"""Match literal role coverage before supplementing it with private web candidates."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import LibraryChunk, LibraryDocument, QuestionBankItem, QuestionReview
from app.providers.question_search import (
    QuestionSearch,
    SearchUnavailable,
    fingerprint,
    keyword_pattern,
    question_lines,
    role_keyword,
)
from app.schemas.question_search import DiscoveredItem, DiscoveryResult, QuestionDiscovery
from app.services.interview_engine.candidate_store import (
    last_fetch,
    list_candidates,
    save_candidates,
)
from app.services.interview_engine.directions import ROLES, match_role

# A broad category is evidence only for generic titles. E.g. 芯片前端 is not Web 前端.
_GENERAL_ROLES = ROLES | {
    "前端",
    "前端开发",
    "前端研发",
    "后端",
    "后端开发",
    "后端研发",
    "服务端",
    "产品经理",
    "运营",
    "算法",
    "算法开发",
    "数据分析",
    "数据分析师",
    "设计师",
    "行为面",
    "人力资源",
    "hr",
    "ai",
    "product manager",
    "front end",
    "back end",
}
_REQUERY_AFTER = timedelta(hours=6)


async def _local_questions(
    db: AsyncSession, user_id: UUID, keyword: str, limit: int
) -> tuple[dict[str, DiscoveredItem], set[str]]:
    """Return visible items and the original web fingerprints their revisions replace."""
    bank, review = QuestionBankItem, QuestionReview
    role_key = keyword.casefold()
    pattern = keyword_pattern(keyword)
    category = match_role(keyword) if role_key in _GENERAL_ROLES else None
    match = (
        bank.role_category == category
        if category
        else or_(
            *(
                field.regexp_match(pattern, flags="i")
                for field in (bank.question_text, bank.topic_label, bank.domain_group)
            )
        )
    )
    # Take one per topic before showing a second variation of the same skill.
    rank = func.row_number().over(
        partition_by=bank.topic_key, order_by=(bank.difficulty_level, bank.id)
    )
    # The reviewer's specialty can survive a rewrite that omits the job title.
    # Each approved review points to one unique question in the official bank.
    rows = await db.execute(
        select(bank.id, bank.topic_key, bank.topic_label, bank.question_text, review.fingerprint)
        .outerjoin(review, (review.bank_question_id == bank.id) & (review.decision == "approve"))
        .where(bank.is_active.is_(True), or_(match, review.role_key == role_key))
        .order_by(rank, bank.topic_key, bank.id)
        .limit(limit * 3)
    )
    items = {}
    replaced: set[str] = set()
    for row in rows:
        if row.fingerprint:
            replaced.add(row.fingerprint)
        items.setdefault(
            fingerprint(row.question_text),
            DiscoveredItem(
                source_type="question_bank",
                source_id=row.id,
                title=row.topic_label,
                question_text=row.question_text,
                topic_key=row.topic_key,
            ),
        )
        if len(items) == limit:
            return items, replaced

    doc, chunk = LibraryDocument, LibraryChunk
    rows = await db.execute(
        select(doc.id.label("document_id"), doc.title, chunk.id, chunk.content)
        .join(chunk, chunk.document_id == doc.id)
        .where(
            or_(doc.user_id == user_id, doc.visibility == "system"),
            or_(chunk.user_id == user_id, chunk.visibility == "system"),
            doc.parse_status.in_(("indexed", "completed")),
            or_(
                *(
                    field.regexp_match(pattern, flags="i")
                    for field in (doc.title, chunk.heading_path, chunk.content)
                )
            ),
        )
        .order_by(doc.updated_at.desc(), chunk.chunk_index, chunk.id)
        .limit(40)
    )
    for row in rows:
        for question in question_lines(row.content):
            key = fingerprint(question)
            if key in replaced:
                continue
            items.setdefault(
                key,
                DiscoveredItem(
                    source_type="library_doc",
                    source_id=row.id,
                    title=row.title,
                    document_id=row.document_id,
                    question_text=question,
                ),
            )
            if len(items) == limit:
                return items, replaced

    # Ungraded editorial exercises fill gaps only after all higher priority
    # local sources. No voter details, raw snippets or review notes are loaded.
    exercises = await db.execute(
        select(review.id, review.practice_text, review.fingerprint)
        .where(review.decision == "practice", review.role_key == role_key)
        .order_by(review.reviewed_at.desc(), review.id)
        .limit(limit * 2)
    )
    for row in exercises:
        if row.fingerprint in items:
            continue
        replaced.add(row.fingerprint)
        items.setdefault(
            fingerprint(row.practice_text),
            DiscoveredItem(
                source_type="reviewed_practice",
                source_id=row.id,
                title="编辑练习题（不计分）",
                question_text=row.practice_text,
            ),
        )
        if len(items) == limit:
            break
    return items, replaced


async def discover_questions(
    db: AsyncSession, *, user_id: UUID, body: QuestionDiscovery
) -> DiscoveryResult:
    keyword = role_keyword(body.role_title)
    role_key = keyword.casefold()
    now = datetime.now(UTC)
    local, replaced = await _local_questions(db, user_id, keyword, body.limit)

    def result(status: str, note: str, extra: list[DiscoveredItem] | None = None):
        return DiscoveryResult(
            role_title=body.role_title,
            web_status=status,
            note=note,
            items=[*local.values(), *(extra or [])][: body.limit],
        )

    if len(local) >= body.limit:
        return result("covered", "本地已找到足够的练习题。")

    excluded = replaced.union(local)

    async def visible_candidates() -> list[DiscoveredItem]:
        rows = await list_candidates(db, user_id=user_id, role_key=role_key, now=now)
        return [
            DiscoveredItem(
                source_type="web",
                source_id=row.id,
                title=row.source_title,
                question_text=row.question_text,
                url=row.source_url,
                fetched_at=row.fetched_at,
                feedback=row.feedback,
            )
            for row in rows
            if row.fingerprint not in excluded
        ]

    cached = await visible_candidates()
    if len(local) + len(cached) >= body.limit:
        return result("cached", "已复用个人候选题。", cached)
    if not body.allow_web:
        return result("not_requested", "本次只查本地资料和个人候选题。", cached)
    url = get_settings().question_search_url.strip()
    if not url:
        return result("disabled", "尚未配置联网搜索服务。", cached)
    latest = await last_fetch(db, user_id=user_id, role_key=role_key)
    if latest and latest > now - _REQUERY_AFTER:
        return result("cached", "近六小时内已查过该岗位，已按你的反馈筛选。", cached)

    # Both callers enter with a read-only transaction. Don't hold the connection over HTTP.
    await db.commit()
    try:
        found = await QuestionSearch(url).search(keyword)
    except SearchUnavailable:
        return result("unavailable", "搜索服务暂时不可用，已保留本地结果。", cached)
    fresh = [q for q in found if q.fingerprint not in excluded]
    if not fresh:
        return result("no_match", "搜索摘要里没有找到更多相关的完整问句。", cached)

    await save_candidates(db, user_id=user_id, role_key=role_key, candidates=fresh, now=now)
    current = await visible_candidates()
    if not current:
        return result("no_match", "检索到的题目已被你标记为不相关或有误。")
    return result("searched", "联网题来自公开搜索摘要，未经核实，仅供练习。", current)
