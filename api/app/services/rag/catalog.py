"""Literal keyword search across visible document titles, headings and indexed text."""

from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library import LibraryChunk, LibraryDocument
from app.schemas.library import (
    LEGACY_FOLDER_MAP,
    LibraryChunkResponse,
    LibraryDocumentListResponse,
    LibraryFolder,
    LibraryListItem,
    LibraryParseStatus,
    LibraryScope,
    LibrarySearchHit,
)


def _visible(model, user_id: UUID, scope: LibraryScope):
    own = model.user_id == user_id
    public = model.visibility == "system"
    return {"private": own, "system": public, "all": or_(own, public)}[scope]


def _chunk_fields():
    # Do not load vector or tsvector payloads for text-only navigation.
    return (
        LibraryChunk.document_id,
        LibraryChunk.id,
        LibraryChunk.chunk_index,
        LibraryChunk.heading_path,
        LibraryChunk.content,
    )


async def read_chunk(
    db: AsyncSession, *, user_id: UUID, document_id: UUID, chunk_id: UUID
) -> LibraryChunkResponse | None:
    row = (
        await db.execute(
            select(*_chunk_fields())
            .join(LibraryDocument, LibraryDocument.id == LibraryChunk.document_id)
            .where(
                LibraryChunk.id == chunk_id,
                LibraryDocument.id == document_id,
                _visible(LibraryDocument, user_id, "all"),
                _visible(LibraryChunk, user_id, "all"),
            )
        )
    ).first()
    return LibraryChunkResponse.model_validate(row) if row else None


def _excerpt(text: str, position: int, length: int, **metadata) -> LibrarySearchHit:
    # PostgreSQL strpos returns a one-based position, in characters rather than bytes.
    offset = position - 1
    left = max(0, offset - 48)
    return LibrarySearchHit(
        excerpt=text[left : offset + length + 64],
        start=offset - left,
        end=offset - left + length,
        **metadata,
    )


async def list_documents(
    db: AsyncSession,
    *,
    user_id: UUID,
    folder: LibraryFolder | None,
    parse_status: LibraryParseStatus | None,
    scope: LibraryScope,
    term: str,
    page: int,
    page_size: int,
) -> LibraryDocumentListResponse:
    filters = [_visible(LibraryDocument, user_id, scope)]
    if parse_status is not None:
        filters.append(LibraryDocument.parse_status == parse_status)
    query = select(LibraryDocument)
    if term:
        needle = func.lower(term)
        title_pos = func.strpos(func.lower(LibraryDocument.title), needle)
        heading_pos = func.coalesce(func.strpos(func.lower(LibraryChunk.heading_path), needle), 0)
        body_pos = func.strpos(func.lower(LibraryChunk.content), needle)
        hits = select(
            *_chunk_fields(), heading_pos.label("heading_pos"), body_pos.label("body_pos")
        )
        hits = hits.where(
            _visible(LibraryChunk, user_id, scope), or_(heading_pos > 0, body_pos > 0)
        )
        # A document counts once, even when a phrase occurs in several overlapping chunks.
        filters.append(
            or_(
                title_pos > 0,
                LibraryDocument.id.in_(hits.with_only_columns(LibraryChunk.document_id)),
            )
        )
        query = query.add_columns(title_pos).order_by((title_pos > 0).desc())

    category = case(LEGACY_FOLDER_MAP, value=LibraryDocument.folder, else_=LibraryDocument.folder)
    counts = await db.execute(select(category, func.count()).where(*filters).group_by(category))
    folder_counts = dict(counts.all())
    total = sum(folder_counts.values()) if folder is None else folder_counts.get(folder, 0)
    if folder is not None:
        filters.append(category == folder)
    rows = await db.execute(
        query.where(*filters)
        .order_by(LibraryDocument.created_at.desc(), LibraryDocument.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items: dict[UUID, LibraryListItem] = {}
    for row in rows:
        item = LibraryListItem.model_validate(row[0])
        if term and row[1]:
            item.match = _excerpt(item.title, row[1], len(term), field="title")
        items[item.id] = item

    # Fetch one best passage per result for this page only, independent of the page size.
    pending = [key for key, item in items.items() if item.match is None]
    if term and pending:
        rank = func.row_number().over(
            partition_by=LibraryChunk.document_id,
            order_by=(
                (heading_pos > 0).desc(),
                LibraryChunk.chunk_index,
                LibraryChunk.id,
            ),
        )
        passages = (
            hits.where(LibraryChunk.document_id.in_(pending))
            .add_columns(rank.label("position"))
            .subquery()
        )
        for chunk in await db.execute(select(passages).where(passages.c.position == 1)):
            items[chunk.document_id].match = _excerpt(
                chunk.heading_path if chunk.heading_pos else chunk.content,
                chunk.heading_pos or chunk.body_pos,
                len(term),
                field="heading" if chunk.heading_pos else "content",
                chunk_id=chunk.id,
                chunk_index=chunk.chunk_index,
                heading_path=chunk.heading_path,
            )
    return LibraryDocumentListResponse(
        items=list(items.values()),
        total=total,
        page=page,
        page_size=page_size,
        folder_counts=folder_counts,
    )
