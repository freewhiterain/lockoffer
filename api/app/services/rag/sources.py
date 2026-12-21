"""Revalidate the exact indexed chunks, without rewriting saved excerpts."""

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LibraryChunk, LibraryDocument

SourceKey = tuple[UUID, UUID]


def source_key(item: Mapping[str, Any]) -> SourceKey | None:
    try:
        return UUID(str(item.get("document_id"))), UUID(str(item.get("chunk_id")))
    except ValueError:
        return None


async def live_sources(db: AsyncSession, user_id: UUID, keys: set[SourceKey]) -> set[SourceKey]:
    if not keys:
        return set()
    rows = await db.execute(
        select(LibraryChunk.document_id, LibraryChunk.id)
        .join(LibraryDocument, LibraryDocument.id == LibraryChunk.document_id)
        .where(
            LibraryChunk.id.in_({chunk for _, chunk in keys}),
            or_(LibraryChunk.user_id == user_id, LibraryChunk.visibility == "system"),
            or_(LibraryDocument.user_id == user_id, LibraryDocument.visibility == "system"),
            LibraryDocument.parse_status.in_(["indexed", "completed"]),
        )
    )
    return {(document, chunk) for document, chunk in rows} & keys


async def available_references(
    db: AsyncSession, user_id: UUID, groups: Iterable[list[dict[str, Any]]]
) -> list[list[dict[str, Any]]]:
    references = list(groups)
    keys = {key for group in references for item in group if (key := source_key(item))}
    live = await live_sources(db, user_id, keys)
    return [
        [
            {**item, "source_available": source_key(item) in live}
            if "document_id" in item or item.get("source_type") == "library_doc"
            else item
            for item in group
        ]
        for group in references
    ]
