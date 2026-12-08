from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library import LibraryChunk, LibraryDocument
from app.providers.embedding import EmbeddingProvider, create_embedding_provider
from app.providers.storage import StorageProvider, create_storage_provider
from app.services.memory_engine.source import upsert_source
from app.services.rag.chunker import chunk_document

EMBEDDING_BATCH_SIZE = 32
ProgressCallback = Callable[[int], Awaitable[None]]


async def index_library_document(
    session: AsyncSession,
    *,
    document_id: UUID,
    user_id: UUID,
    storage: StorageProvider | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    progress_callback: ProgressCallback | None = None,
) -> int:
    """Parse and index one owned library document with bounded embedding batches."""
    document = await session.scalar(
        select(LibraryDocument).where(
            LibraryDocument.id == document_id,
            LibraryDocument.user_id == user_id,
        )
    )
    if document is None:
        raise ValueError("library document not found")

    storage = storage or create_storage_provider()
    embedding_provider = embedding_provider or create_embedding_provider()
    raw_content = await storage.get(document.file_url)
    suffix = Path(document.file_type).suffix or f".{document.file_type.lstrip('.').lower()}"
    chunks = chunk_document(f"document{suffix}", raw_content)
    if not chunks:
        raise ValueError("document contains no indexable chunks")
    if progress_callback is not None:
        await progress_callback(10)

    vectors: list[list[float]] = []
    batch_count = (len(chunks) + EMBEDDING_BATCH_SIZE - 1) // EMBEDDING_BATCH_SIZE
    for batch_index, start in enumerate(range(0, len(chunks), EMBEDDING_BATCH_SIZE)):
        batch = chunks[start : start + EMBEDDING_BATCH_SIZE]
        result = await embedding_provider.embed([chunk.content for chunk in batch])
        if len(result) != len(batch):
            raise ValueError("embedding response count does not match document chunks")
        for vector in result:
            if len(vector) != 1024 or any(not math.isfinite(float(value)) for value in vector):
                raise ValueError("embedding response has an invalid vector")
            vectors.append([float(value) for value in vector])
        if progress_callback is not None:
            await progress_callback(10 + round(80 * (batch_index + 1) / batch_count))

    await session.execute(
        delete(LibraryChunk).where(
            LibraryChunk.document_id == document.id,
            LibraryChunk.user_id == user_id,
        )
    )
    indexed_chunks = [
        LibraryChunk(
            document_id=document.id,
            user_id=user_id,
            chunk_index=chunk.chunk_index,
            heading_path=chunk.heading_path,
            content=chunk.content,
            embedding=vector,
            tsv=func.to_tsvector("simple", chunk.content),
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    session.add_all(indexed_chunks)
    source_text = "\n\n".join(
        f"{chunk.heading_path or ''}\n{chunk.content}" for chunk in chunks
    )[:12_000]
    await upsert_source(
        session,
        user_id=user_id,
        source_type="library_doc",
        ref_id=document.id,
        version=1,
        occurred_at=document.created_at,
        content_text=f"{document.title}\n{source_text}",
    )
    document.chunk_count = len(chunks)
    document.parse_status = "indexed"
    await session.flush()
    if progress_callback is not None:
        await progress_callback(95)
    return len(chunks)
