from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.question_bank import QuestionBankItem
from app.models.question_review import QuestionReview
from app.providers.embedding import EmbeddingProvider, create_embedding_provider
from app.providers.question_search import fingerprint as text_fingerprint
from app.services.interview_engine.blueprint import (
    BlueprintSlot,
    contains_answer_hint,
    question_recency,
)
from app.services.interview_engine.rubric import parse_rubric
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_term, normalize_topic
from app.services.rag.retriever import EMBEDDING_DIMENSIONS, embed_query

_ACTIVE_FLAG = TypeAdapter(bool)


def make_question_fingerprint(
    *,
    topic_key: str,
    difficulty_level: int,
    question_text: str,
) -> str:
    compact = re.sub(r"\s+", "", question_text.strip().lower())
    raw = f"{topic_key.strip().lower()}|{int(difficulty_level)}|{compact}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _embedding_search_text(item: Mapping[str, Any]) -> str:
    parts = [
        str(item.get("topic_label") or ""),
        str(item.get("domain_group") or ""),
        str(item.get("question_text") or ""),
        str(item.get("reference_outline") or ""),
    ]
    rubric = item.get("rubric_json") or []
    if isinstance(rubric, list):
        for entry in rubric:
            if isinstance(entry, dict):
                parts.append(str(entry.get("point") or ""))
                parts.append(str(entry.get("detail") or ""))
    return "\n".join(part for part in parts if part.strip())[:2000]


async def indexed_bank_values(
    items: Sequence[Mapping[str, Any]], provider: EmbeddingProvider
) -> list[dict[str, Any]]:
    """Prepare vectors before acquiring any publication locks."""
    texts = [_embedding_search_text(item) for item in items]
    vectors = await provider.embed(texts)
    indexed = []
    for item, vector, search_text in zip(items, vectors, texts, strict=True):
        if len(vector) != EMBEDDING_DIMENSIONS or any(
            not math.isfinite(float(val)) for val in vector
        ):
            raise ValueError("invalid question bank embedding vector")
        indexed.append(
            {
                **item,
                "embedding": [float(val) for val in vector],
                "tsv": func.to_tsvector("simple", search_text),
            }
        )
    return indexed


def _string_list(value: Any, limit: int, *, default: tuple[str, ...] = ()) -> list[str]:
    if not isinstance(value, list):
        return list(default)
    cleaned = (str(entry).strip() for entry in value)
    return [entry for entry in cleaned if entry][:limit]


def _normalize_import_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Keep the first eligible item per fingerprint, validating before any writes."""
    normalized: list[dict[str, Any]] = []
    seen_fps: set[str] = set()
    for index, raw in enumerate(items, 1):
        if raw.get("source_type") == "community_review":
            # Reserved for the reviewer transaction that also inserts the audit row.
            continue
        topic_raw = str(raw.get("topic_key", "")).strip()
        topic = normalize_topic(topic_raw)
        if topic is None:
            continue
        question_text = str(raw.get("question_text", "")).strip()
        if len(question_text) < 12:
            continue
        difficulty = max(1, min(3, int(raw.get("difficulty_level", 2))))
        fp = str(raw.get("fingerprint") or "").strip() or make_question_fingerprint(
            topic_key=topic.topic_key,
            difficulty_level=difficulty,
            question_text=question_text,
        )
        if fp in seen_fps:
            continue
        seen_fps.add(fp)
        try:
            is_active = _ACTIVE_FLAG.validate_python(raw.get("is_active", True))
        except ValidationError:
            raise ValueError(f"Question {index}: is_active must be a boolean") from None
        try:
            rubric = parse_rubric(raw.get("rubric_json"))
        except ValueError as error:
            raise ValueError(f"Question {index}: rubric_json {error}") from error
        normalized.append(
            {
                "fingerprint": fp,
                "topic_key": topic.topic_key,
                "topic_label": str(raw.get("topic_label") or topic.topic_label)[:120],
                "role_category": str(raw.get("role_category") or topic.role_category)[:40],
                "domain_group": str(raw.get("domain_group") or topic.domain_group)[:60],
                "difficulty_level": difficulty,
                "question_text": question_text,
                "rubric_json": rubric[:8],
                "followups_json": _string_list(raw.get("followups_json"), 4),
                "reference_outline": str(raw.get("reference_outline") or "").strip()[:3000],
                "common_pitfalls": _string_list(raw.get("common_pitfalls"), 6),
                "company_tags": _string_list(raw.get("company_tags"), 8, default=("通用",)),
                "source_type": str(raw.get("source_type") or "gpt_refined")[:40],
                "source_refs": _string_list(raw.get("source_refs"), 8),
                "is_active": is_active,
            }
        )

    return normalized


async def _exclude_reviewed_items(
    session: AsyncSession, chunk: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    # Imported rows may carry different legacy fingerprints even for identical text.
    keys = [text_fingerprint(item["question_text"]) for item in chunk]
    protected = set(
        await session.scalars(
            select(QuestionReview.fingerprint)
            .where(QuestionReview.fingerprint.in_(keys))
            .union_all(
                select(QuestionReview.published_fingerprint).where(
                    QuestionReview.published_fingerprint.in_(keys)
                )
            )
        )
    )
    return [item for item, key in zip(chunk, keys, strict=True) if key not in protected]


async def upsert_question_bank_items(
    session: AsyncSession,
    items: Sequence[Mapping[str, Any]],
    *,
    embedding_provider: EmbeddingProvider | None = None,
    batch_size: int = 32,
) -> int:
    """Idempotently upsert structured interview questions with pgvector + TSVECTOR."""
    normalized = _normalize_import_items(items)
    if not normalized:
        return 0

    provider = embedding_provider or create_embedding_provider()
    total_upserted = 0
    # Serialize imports against editorial writes, leaving all discovery reads available.
    await session.execute(text("LOCK TABLE question_reviews IN ROW EXCLUSIVE MODE"))
    for start in range(0, len(normalized), batch_size):
        chunk = await _exclude_reviewed_items(session, normalized[start : start + batch_size])
        if not chunk:
            continue
        for item in await indexed_bank_values(chunk, provider):
            # Legacy fingerprints may stay stable when the topic or difficulty changes.
            stmt = pg_insert(QuestionBankItem).values(**item)
            stmt = stmt.on_conflict_do_update(
                index_elements=[QuestionBankItem.fingerprint],
                where=QuestionBankItem.source_type != "community_review",
                set_={name: stmt.excluded[name] for name in item if name != "fingerprint"},
            )
            result = await session.execute(stmt.returning(QuestionBankItem.id))
            if result.scalar_one_or_none() is not None:
                total_upserted += 1
    await session.flush()
    return total_upserted


async def pick_bank_questions_for_slots(
    session: AsyncSession,
    slots: Sequence[BlueprintSlot],
    *,
    recent_questions: Sequence[str] = (),
    attempted_questions: Sequence[str] | None = None,
) -> dict[int, QuestionBankItem]:
    """Select best matching active QuestionBankItem for each blueprint slot."""
    if not slots:
        return {}
    topic_keys = list({slot.topic_key for slot in slots})
    candidates = list(
        (
            await session.scalars(
                select(QuestionBankItem)
                .where(
                    QuestionBankItem.is_active.is_(True),
                    QuestionBankItem.topic_key.in_(topic_keys),
                )
                .order_by(QuestionBankItem.updated_at.desc(), QuestionBankItem.id)
            )
        ).all()
    )
    if not candidates:
        return {}

    by_topic: dict[str, list[QuestionBankItem]] = {}
    for item in candidates:
        by_topic.setdefault(item.topic_key, []).append(item)

    recency = question_recency(recent_questions)
    attempted = recency if attempted_questions is None else question_recency(attempted_questions)
    chosen_ids: set[Any] = set()
    picked: dict[int, QuestionBankItem] = {}

    for slot in slots:
        # Draft sessions influence rotation but don't exhaust a focused practice pool.
        # A review angle always calls for a new prompt, even across drafts.
        excluded = recency if slot.review_angle else attempted if slot.is_focus else ()
        # A missing level should use a generated prompt at the requested level.
        pool = [
            item
            for item in by_topic.get(slot.topic_key, [])
            if item.id not in chosen_ids
            and item.difficulty_level == slot.difficulty_level
            and not contains_answer_hint(item.question_text)
            and normalize_term(item.question_text) not in excluded
        ]
        if not pool:
            continue
        # Prefer unseen questions, then the least recently asked one.
        pool.sort(
            key=lambda item: (
                -recency.get(normalize_term(item.question_text), len(recent_questions)),
                0 if item.source_type == "gpt_refined" else 1,
                str(item.id),
            )
        )
        selected = pool[0]
        chosen_ids.add(selected.id)
        picked[slot.order] = selected
    return picked


async def search_question_bank(
    session: AsyncSession,
    *,
    query_text: str | None = None,
    topic_key: str | None = None,
    role_category: str | None = None,
    domain_group: str | None = None,
    difficulty_level: int | None = None,
    page: int = 1,
    page_size: int = 20,
    embedding_provider: EmbeddingProvider | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Query structured + pgvector question bank with optional hybrid search."""
    cleaned_query = (query_text or "").strip()
    if cleaned_query:
        provider = embedding_provider or create_embedding_provider()
        vector = await embed_query(provider, cleaned_query)
        embedding_literal = "[" + ",".join(f"{v:.8f}" for v in vector) + "]"
        escaped = cleaned_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        await session.execute(text("SET LOCAL hnsw.ef_search = 80"))
        where_parts = ["is_active IS TRUE"]
        params: dict[str, Any] = {
            "embedding": embedding_literal,
            "query": cleaned_query,
            "escaped": escaped,
            "limit": page_size,
            "offset": (page - 1) * page_size,
        }
        if topic_key:
            topic = normalize_topic(topic_key)
            where_parts.append("topic_key = :topic_key")
            params["topic_key"] = topic.topic_key if topic else topic_key
        if role_category:
            where_parts.append("role_category = :role_category")
            params["role_category"] = role_category
        if domain_group:
            where_parts.append("domain_group = :domain_group")
            params["domain_group"] = domain_group
        if difficulty_level is not None:
            where_parts.append("difficulty_level = :difficulty_level")
            params["difficulty_level"] = difficulty_level
        where_parts.append(
            "(question_text ILIKE '%' || :escaped || '%' ESCAPE '\\' "
            "OR topic_label ILIKE '%' || :escaped || '%' ESCAPE '\\' "
            "OR domain_group ILIKE '%' || :escaped || '%' ESCAPE '\\' "
            "OR reference_outline ILIKE '%' || :escaped || '%' ESCAPE '\\' "
            "OR tsv @@ plainto_tsquery('simple', :query) "
            "OR (1.0 - (embedding <=> CAST(:embedding AS vector))) >= 0.22)"
        )

        where_sql = " AND ".join(where_parts)
        stmt = text(
            f"""
            SELECT id, topic_key, topic_label, role_category, domain_group,
                   difficulty_level, question_text, rubric_json, followups_json,
                   reference_outline, common_pitfalls, company_tags, source_type,
                   (
                       (1.0 - (embedding <=> CAST(:embedding AS vector)))
                       + CASE
                           WHEN question_text ILIKE '%' || :escaped || '%' ESCAPE '\\'
                                OR topic_label ILIKE '%' || :escaped || '%' ESCAPE '\\'
                           THEN 0.8 ELSE 0.0
                         END
                       + ts_rank_cd(tsv, plainto_tsquery('simple', :query))
                   ) AS score
            FROM question_bank
            WHERE {where_sql}
            ORDER BY score DESC, id
            LIMIT :limit OFFSET :offset
            """
        )
        count_stmt = text(f"SELECT count(*) FROM question_bank WHERE {where_sql}")
        total = int((await session.execute(count_stmt, params)).scalar_one() or 0)
        rows = (await session.execute(stmt, params)).mappings().all()
        items = [
            {
                "id": str(row["id"]),
                "topic_key": row["topic_key"],
                "topic_label": row["topic_label"],
                "role_category": row["role_category"],
                "domain_group": row["domain_group"],
                "difficulty_level": row["difficulty_level"],
                "question_text": row["question_text"],
                "rubric": row["rubric_json"],
                "followups": row["followups_json"],
                "reference_outline": row["reference_outline"],
                "common_pitfalls": row["common_pitfalls"],
                "company_tags": row["company_tags"],
                "source_type": row["source_type"],
            }
            for row in rows
        ]
        return items, total

    filters = [QuestionBankItem.is_active.is_(True)]
    if topic_key:
        topic = normalize_topic(topic_key)
        filters.append(QuestionBankItem.topic_key == (topic.topic_key if topic else topic_key))
    if role_category:
        filters.append(QuestionBankItem.role_category == role_category)
    if domain_group:
        filters.append(QuestionBankItem.domain_group == domain_group)
    if difficulty_level is not None:
        filters.append(QuestionBankItem.difficulty_level == difficulty_level)

    total = int(await session.scalar(select(func.count(QuestionBankItem.id)).where(*filters)) or 0)
    rows = list(
        (
            await session.scalars(
                select(QuestionBankItem)
                .where(*filters)
                .order_by(
                    QuestionBankItem.domain_group,
                    QuestionBankItem.topic_key,
                    QuestionBankItem.difficulty_level,
                    QuestionBankItem.id,
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return [
        {
            "id": str(row.id),
            "topic_key": row.topic_key,
            "topic_label": row.topic_label,
            "role_category": row.role_category,
            "domain_group": row.domain_group,
            "difficulty_level": row.difficulty_level,
            "question_text": row.question_text,
            "rubric": row.rubric_json,
            "followups": row.followups_json,
            "reference_outline": row.reference_outline,
            "common_pitfalls": row.common_pitfalls,
            "company_tags": row.company_tags,
            "source_type": row.source_type,
        }
        for row in rows
    ], total


def rubric_summary_for_topic(topic_key: str) -> str:
    topic = TAXONOMY.get(topic_key)
    return topic.topic_label if topic else topic_key
