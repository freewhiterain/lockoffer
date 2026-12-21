"""Match literal role coverage before supplementing it with private web candidates."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TypeVar
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    LibraryChunk,
    LibraryDocument,
    QuestionBankItem,
    QuestionCandidate,
    QuestionReview,
)
from app.providers.question_search import (
    QuestionSearch,
    SearchUnavailable,
    WebQuestion,
    fingerprint,
    keyword_pattern,
    prompt_fingerprints,
    question_lines,
    role_keyword,
    social_request,
)
from app.schemas.question_search import DiscoveredItem, DiscoveryResult, QuestionDiscovery
from app.services.interview_engine.candidate_ranking import rank_web_candidates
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


@dataclass
class _LocalMatches:
    """First source wins, including the original fingerprints of editorial rewrites."""

    limit: int
    items: dict[str, DiscoveredItem] = field(default_factory=dict)
    replaced: set[str] = field(default_factory=set)

    @property
    def full(self) -> bool:
        return len(self.items) >= self.limit


async def _fill_from_bank(
    db: AsyncSession, keyword: str, pattern: str, matches: _LocalMatches
) -> None:
    bank, review = QuestionBankItem, QuestionReview
    role_key = keyword.casefold()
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
        .limit(matches.limit * 3)
    )
    for row in rows:
        if row.fingerprint:
            matches.replaced.add(row.fingerprint)
        matches.items.setdefault(
            fingerprint(row.question_text),
            DiscoveredItem(
                source_type="question_bank",
                source_id=row.id,
                title=row.topic_label,
                question_text=row.question_text,
                topic_key=row.topic_key,
            ),
        )
        if matches.full:
            return


async def _fill_from_library(
    db: AsyncSession, user_id: UUID, pattern: str, matches: _LocalMatches
) -> None:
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
            if key in matches.replaced:
                continue
            matches.items.setdefault(
                key,
                DiscoveredItem(
                    source_type="library_doc",
                    source_id=row.id,
                    title=row.title,
                    document_id=row.document_id,
                    question_text=question,
                ),
            )
            if matches.full:
                return


async def _fill_from_practice(db: AsyncSession, role_key: str, matches: _LocalMatches) -> None:
    # Ungraded editorial exercises fill gaps only after all higher priority
    # local sources. No voter details, raw snippets or review notes are loaded.
    review = QuestionReview
    exercises = await db.execute(
        select(review.id, review.practice_text, review.fingerprint)
        .where(review.decision == "practice", review.role_key == role_key)
        .order_by(review.reviewed_at.desc(), review.id)
        .limit(matches.limit * 2)
    )
    for row in exercises:
        if row.fingerprint in matches.items:
            continue
        matches.replaced.add(row.fingerprint)
        matches.items.setdefault(
            fingerprint(row.practice_text),
            DiscoveredItem(
                source_type="reviewed_practice",
                source_id=row.id,
                title="编辑练习题（不计分）",
                question_text=row.practice_text,
            ),
        )
        if matches.full:
            break


async def _local_questions(
    db: AsyncSession, user_id: UUID, keyword: str, limit: int
) -> tuple[dict[str, DiscoveredItem], set[str]]:
    """Return visible items and the original web fingerprints their revisions replace."""
    matches = _LocalMatches(limit)
    pattern = keyword_pattern(keyword)
    await _fill_from_bank(db, keyword, pattern, matches)
    if not matches.full:
        await _fill_from_library(db, user_id, pattern, matches)
    if not matches.full:
        await _fill_from_practice(db, keyword.casefold(), matches)
    return matches.items, matches.replaced


async def _blocked_prompts(
    db: AsyncSession, user_id: UUID, role_key: str, variants: list[set[str]]
) -> set[str]:
    """Read only decisions that could affect this short list, including polite variants."""
    if not variants:
        return set()
    keys = set().union(*variants)
    rejected = select(QuestionReview.fingerprint).where(
        QuestionReview.decision == "reject", QuestionReview.fingerprint.in_(keys)
    )
    dismissed = select(QuestionCandidate.fingerprint).where(
        QuestionCandidate.user_id == user_id,
        QuestionCandidate.role_key == role_key,
        QuestionCandidate.feedback.in_(("irrelevant", "incorrect")),
        QuestionCandidate.fingerprint.in_(keys),
    )
    return set(await db.scalars(rejected.union_all(dismissed)))


_Candidate = TypeVar("_Candidate", QuestionCandidate, WebQuestion)


async def _eligible_prompts(
    db: AsyncSession, user_id: UUID, role_key: str, excluded: set[str], rows: list[_Candidate]
) -> list[_Candidate]:
    variants = [prompt_fingerprints(item.question_text) for item in rows]
    seen = excluded | await _blocked_prompts(db, user_id, role_key, variants)
    eligible = []
    for item, keys in zip(rows, variants, strict=True):
        if not keys.isdisjoint(seen) or social_request(item.question_text):
            continue
        eligible.append(item)
        seen.update(keys)
    return eligible


async def _visible_candidates(
    db: AsyncSession, user_id: UUID, role_key: str, now: datetime, excluded: set[str]
) -> list[DiscoveredItem]:
    rows = await list_candidates(db, user_id=user_id, role_key=role_key, now=now)
    rows = await _eligible_prompts(db, user_id, role_key, excluded, rows)
    visible = [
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
    ]
    return rank_web_candidates(role_key, visible)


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

    cached = await _visible_candidates(db, user_id, role_key, now, excluded)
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
    fresh = await _eligible_prompts(db, user_id, role_key, excluded, found)
    if not fresh:
        return result("no_match", "搜索摘要里没有找到更多相关的完整问句。", cached)

    await save_candidates(db, user_id=user_id, role_key=role_key, candidates=fresh, now=now)
    current = await _visible_candidates(db, user_id, role_key, now, excluded)
    if not current:
        return result("no_match", "检索到的题目已被你标记为不相关或有误。")
    return result("searched", "联网题来自公开搜索摘要，未经核实，仅供练习。", current)
