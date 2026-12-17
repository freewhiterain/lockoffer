from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.library import LibraryChunk, LibraryDocument
from app.providers.embedding import EmbeddingProvider, create_embedding_provider
from app.services.rag.chunker import DocumentChunk, chunk_document

_PendingDocument = tuple[LibraryDocument, list[DocumentChunk]]


def _prepare_documents(
    records: list[dict[str, Any]], existing_urls: set[str]
) -> list[_PendingDocument]:
    """Reserve a URL only after successfully parsing its first usable document."""
    pending: list[_PendingDocument] = []
    for rec in records:
        file_url = str(rec["file_url"])[:500]
        if file_url in existing_urls:
            continue
        raw_bytes = str(rec["content"]).encode("utf-8")
        try:
            chunks = chunk_document("doc.md", raw_bytes)
        except Exception:
            continue
        if not chunks:
            continue
        # Bound the number of chunks retained from very long books.
        chunks = chunks[:24]
        doc = LibraryDocument(
            user_id=None,
            visibility="system",
            folder=str(rec.get("folder") or "notes")[:40],
            title=str(rec.get("title") or "未命名知识文档")[:255],
            file_type="md",
            file_url=file_url,
            file_size_bytes=len(raw_bytes),
            parse_status="indexed",
            chunk_count=len(chunks),
        )
        pending.append((doc, chunks))
        existing_urls.add(file_url)
    return pending


async def _index_batch(
    session: AsyncSession,
    documents: list[_PendingDocument],
    provider: EmbeddingProvider,
    embed_batch_size: int,
) -> int:
    """Allocate document IDs and stage their vectors in the caller's transaction."""
    for doc, _ in documents:
        session.add(doc)
    await session.flush()
    chunks = [(doc, chunk) for doc, parts in documents for chunk in parts]
    indexed = 0
    for start in range(0, len(chunks), embed_batch_size):
        batch = chunks[start : start + embed_batch_size]
        vectors = await provider.embed([chunk.content for _, chunk in batch])
        models = [
            LibraryChunk(
                document_id=doc.id,
                user_id=None,
                visibility="system",
                chunk_index=chunk.chunk_index,
                heading_path=chunk.heading_path,
                content=chunk.content,
                embedding=vec,
                tsv=func.to_tsvector("simple", chunk.content),
            )
            for (doc, chunk), vec in zip(batch, vectors, strict=True)
        ]
        session.add_all(models)
        indexed += len(models)
    return indexed


async def ingest_jsonl_records(
    records: list[dict[str, Any]],
    *,
    replace_existing: bool = False,
    embed_batch_size: int = 128,
) -> tuple[int, int]:
    """Ingest cleaned public markdown records into system library_documents + library_chunks."""
    embedding_provider = create_embedding_provider()

    docs_ingested = 0
    chunks_ingested = 0

    async with AsyncSessionLocal() as session:
        if replace_existing:
            await session.execute(delete(LibraryChunk).where(LibraryChunk.visibility == "system"))
            await session.execute(
                delete(LibraryDocument).where(LibraryDocument.visibility == "system")
            )
            await session.commit()

        existing_urls = set(
            (
                await session.scalars(
                    select(LibraryDocument.file_url).where(LibraryDocument.visibility == "system")
                )
            ).all()
        )

        pending_docs = _prepare_documents(records, existing_urls)

        # Commit in manageable transactions of 50 docs
        for start in range(0, len(pending_docs), 50):
            slice_docs = pending_docs[start : start + 50]
            chunks_ingested += await _index_batch(
                session, slice_docs, embedding_provider, embed_batch_size
            )
            await session.commit()
            docs_ingested += len(slice_docs)
            if docs_ingested % 200 == 0 or docs_ingested == len(pending_docs):
                print(
                    f"[public_library] committed {docs_ingested}/{len(pending_docs)} docs "
                    f"({chunks_ingested} chunks)",
                    flush=True,
                )

    return docs_ingested, chunks_ingested


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest cleaned public knowledge JSONL into LockOffer PostgreSQL + pgvector."
    )
    parser.add_argument("--input", type=Path, help="Path to JSONL file (or use --stdin)")
    parser.add_argument("--stdin", action="store_true", help="Read JSONL from stdin")
    parser.add_argument(
        "--replace", action="store_true", help="Clear existing system public docs first"
    )
    args = parser.parse_args()

    lines: list[str]
    if args.stdin:
        lines = sys.stdin.read().splitlines()
    elif args.input:
        lines = args.input.read_text(encoding="utf-8").splitlines()
    else:
        raise SystemExit("Provide --input <file.jsonl> or --stdin")

    records = [json.loads(line) for line in lines if line.strip()]
    docs, chunks = asyncio.run(ingest_jsonl_records(records, replace_existing=args.replace))
    print(f"DONE: docs={docs} chunks={chunks}", flush=True)


if __name__ == "__main__":
    main()
