from __future__ import annotations

import math
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.providers.embedding import EmbeddingProvider

EMBEDDING_DIMENSIONS = 1024

_HYBRID_SEARCH = text(
    """
    WITH searchable_chunks AS NOT MATERIALIZED (
        SELECT c.id, c.document_id, c.heading_path, c.content, c.embedding, c.tsv
        FROM library_chunks AS c
        JOIN library_documents AS d ON d.id = c.document_id
        WHERE d.parse_status IN ('indexed', 'completed')
          AND (d.user_id = :user_id OR (:include_public IS TRUE AND d.visibility = 'system'))
          AND (c.user_id = :user_id OR (:include_public IS TRUE AND c.visibility = 'system'))
          AND (:document_filter IS FALSE OR c.document_id = ANY(:document_ids))
    ),
    semantic AS (
        SELECT c.id, c.document_id, c.heading_path, c.content,
               c.embedding <=> CAST(:embedding AS vector) AS cosine_distance,
               ROW_NUMBER() OVER (
                   ORDER BY c.embedding <=> CAST(:embedding AS vector), c.id
               ) AS rank_sem
        FROM searchable_chunks AS c
        WHERE c.embedding IS NOT NULL
        ORDER BY c.embedding <=> CAST(:embedding AS vector), c.id
        LIMIT :over_fetch
    ),
    keyword AS (
        SELECT c.id, c.document_id, c.heading_path, c.content,
               ROW_NUMBER() OVER (
                   ORDER BY (
                       CASE
                           WHEN c.content ILIKE '%' || :escaped_query || '%' ESCAPE '\' THEN 2.0
                           ELSE 0.0
                       END
                       + ts_rank_cd(c.tsv, plainto_tsquery('simple', :query))
                   ) DESC,
                   c.id
               ) AS rank_kw
        FROM searchable_chunks AS c
        WHERE c.content ILIKE '%' || :escaped_query || '%' ESCAPE '\'
           OR c.tsv @@ plainto_tsquery('simple', :query)
        ORDER BY (
            CASE WHEN c.content ILIKE '%' || :escaped_query || '%' ESCAPE '\' THEN 2.0 ELSE 0.0 END
            + ts_rank_cd(c.tsv, plainto_tsquery('simple', :query))
        ) DESC, c.id
        LIMIT :over_fetch
    ),
    fused AS (
        SELECT COALESCE(s.id, k.id) AS id,
               COALESCE(s.document_id, k.document_id) AS document_id,
               COALESCE(s.heading_path, k.heading_path) AS heading_path,
               COALESCE(s.content, k.content) AS content,
               COALESCE(1.0 / (:rrf_k + s.rank_sem), 0.0)
               + COALESCE(1.0 / (:rrf_k + k.rank_kw), 0.0) AS rrf_score
        FROM semantic AS s
        FULL OUTER JOIN keyword AS k ON s.id = k.id
        WHERE :require_positive_match IS FALSE
           OR k.id IS NOT NULL
           OR s.cosine_distance < 1.0
    )
    SELECT f.id, f.document_id, d.title AS doc_title,
           f.heading_path, f.content, f.rrf_score
    FROM fused AS f
    JOIN library_documents AS d ON d.id = f.document_id
    ORDER BY
        CASE WHEN d.user_id = :user_id THEN 0.004 ELSE 0.0 END + f.rrf_score DESC,
        f.id
    LIMIT :result_limit
    """
).bindparams(bindparam("document_ids", type_=ARRAY(PGUUID(as_uuid=True))))


def _validated_vector(query_embedding: Sequence[float]) -> list[float]:
    if len(query_embedding) != EMBEDDING_DIMENSIONS:
        raise ValueError(f"query embedding must contain {EMBEDDING_DIMENSIONS} dimensions")
    vector = [float(value) for value in query_embedding]
    if any(not math.isfinite(value) for value in vector):
        raise ValueError("query embedding values must be finite numbers")
    return vector


async def embed_query(provider: EmbeddingProvider, query: str) -> list[float]:
    """Translate single-query provider failures before issuing a pgvector search."""
    try:
        (vector,) = await provider.embed([query])
        return _validated_vector(vector)
    except Exception as exc:
        raise APIError(503, 50301, "检索服务暂时不可用，请稍后重试") from exc


async def hybrid_search_chunks(
    session: AsyncSession,
    *,
    user_id: UUID,
    query_text: str,
    query_embedding: Sequence[float],
    document_ids: Sequence[UUID] | None = None,
    limit: int = 5,
    rrf_k: int = 60,
    over_fetch: int = 20,
    include_public: bool = False,
    require_positive_match: bool = False,
) -> list[dict[str, object]]:
    """Fuse semantic and keyword rankings, optionally requiring a positive signal.

    A positive rank alone says nothing about similarity. For automatic citations
    require either a keyword hit or strictly positive cosine similarity.
    """
    query = query_text.strip()
    if not query:
        return []
    vector = _validated_vector(query_embedding)
    if not 1 <= limit <= 20 or rrf_k < 1 or not 1 <= over_fetch <= 100:
        raise ValueError("invalid RRF retrieval limits")

    selected_ids = list(document_ids) if document_ids is not None else None
    if selected_ids == []:
        return []

    embedding_literal = "[" + ",".join(f"{value:.8f}" for value in vector) + "]"
    await session.execute(text("SET LOCAL hnsw.ef_search = 100"))
    rows = (
        (
            await session.execute(
                _HYBRID_SEARCH,
                {
                    "embedding": embedding_literal,
                    "user_id": user_id,
                    "include_public": include_public,
                    "require_positive_match": require_positive_match,
                    "document_filter": selected_ids is not None,
                    "document_ids": selected_ids,
                    "query": query,
                    "escaped_query": (
                        query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    ),
                    "over_fetch": over_fetch,
                    "rrf_k": rrf_k,
                    "result_limit": limit,
                },
            )
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]
