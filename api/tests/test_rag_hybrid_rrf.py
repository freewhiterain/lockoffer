from io import BytesIO
from uuid import uuid4

import pymupdf
import pytest
from docx import Document
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.jobs import execute_async_job
from app.models.jobs import AsyncJob
from app.models.library import LibraryChunk, LibraryDocument
from app.models.memory import MemorySource
from app.models.users import User
from app.providers.embedding import MockEmbeddingProvider
from app.providers.storage import LocalStorageProvider
from app.services.rag.chunker import (
    MAX_DOCUMENT_BYTES,
    DocumentParseError,
    chunk_document,
)
from app.services.rag.retriever import hybrid_search_chunks


def test_markdown_structure_aware_chunking() -> None:
    long_paragraph = " ".join(
        "Kafka 幂等键能够让消费者在重复投递时识别同一业务事件。" for _ in range(36)
    )
    markdown = (
        "# 消息系统\n\n"
        "## Kafka 幂等\n\n"
        f"{long_paragraph}\n\n"
        "### Offset 提交\n\n"
        "提交 offset 之前先完成业务写入，避免消息丢失。"
    )

    chunks = chunk_document("面经.md", markdown.encode("utf-8"))

    assert len(chunks) >= 3
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(len(chunk.content) <= 650 for chunk in chunks)
    kafka_chunks = [chunk for chunk in chunks if chunk.heading_path == "消息系统 > Kafka 幂等"]
    assert len(kafka_chunks) >= 2
    assert kafka_chunks[0].content[-80:] in kafka_chunks[1].content
    assert any(chunk.heading_path == "消息系统 > Kafka 幂等 > Offset 提交" for chunk in chunks)


def test_document_parser_supports_pdf_docx_and_utf8_text() -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "PostgreSQL vector search supports semantic retrieval.")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    word = Document()
    word.add_heading("Kafka Architecture", level=1)
    word.add_paragraph("The consumer commits its offset after the database transaction.")
    docx_buffer = BytesIO()
    word.save(docx_buffer)

    pdf_chunks = chunk_document("architecture.pdf", pdf_bytes)
    docx_chunks = chunk_document("architecture.docx", docx_buffer.getvalue())
    text_chunks = chunk_document("notes.txt", "幂等键保证重复消息只生效一次。".encode())

    assert "PostgreSQL vector search" in pdf_chunks[0].content
    assert docx_chunks[0].heading_path == "Kafka Architecture"
    assert "commits its offset" in docx_chunks[0].content
    assert "幂等键" in text_chunks[0].content


def test_document_parser_rejects_unsupported_empty_and_oversized_files() -> None:
    with pytest.raises(DocumentParseError, match="仅支持"):
        chunk_document("payload.exe", b"not a document")
    with pytest.raises(DocumentParseError, match="为空"):
        chunk_document("empty.md", b"  \n")
    with pytest.raises(DocumentParseError, match="20 MiB"):
        chunk_document("large.txt", b"x" * (MAX_DOCUMENT_BYTES + 1))


async def test_hybrid_rrf_boosts_exact_keyword_and_semantic_hit(db_session) -> None:
    user_a = User(email=f"rag-a-{uuid4()}@example.test", password_hash="hash", name="A")
    user_b = User(email=f"rag-b-{uuid4()}@example.test", password_hash="hash", name="B")
    db_session.add_all([user_a, user_b])
    await db_session.flush()

    docs = [
        LibraryDocument(
            user_id=user_a.id,
            folder="project",
            title="Exact + semantic",
            file_type="md",
            file_url="users/a/exact.md",
            file_size_bytes=100,
            parse_status="completed",
            chunk_count=1,
        ),
        LibraryDocument(
            user_id=user_a.id,
            folder="notes",
            title="Semantic only",
            file_type="md",
            file_url="users/a/semantic.md",
            file_size_bytes=100,
            parse_status="completed",
            chunk_count=1,
        ),
        LibraryDocument(
            user_id=user_a.id,
            folder="notes",
            title="Keyword only",
            file_type="md",
            file_url="users/a/keyword.md",
            file_size_bytes=100,
            parse_status="completed",
            chunk_count=1,
        ),
        LibraryDocument(
            user_id=user_b.id,
            folder="notes",
            title="Other user secret",
            file_type="md",
            file_url="users/b/private.md",
            file_size_bytes=100,
            parse_status="completed",
            chunk_count=1,
        ),
    ]
    db_session.add_all(docs)
    await db_session.flush()

    vector = [1.0] + [0.0] * 1023
    semantic_vector = [0.99, 0.1410673598] + [0.0] * 1022
    far_vector = [0.0, 1.0] + [0.0] * 1022
    contents = [
        "Kafka 幂等键用于阻止重复消费，事务提交后更新 offset。",
        "消费者去重依赖稳定业务键和数据库唯一约束。",
        "Kafka consumer configuration and transaction settings.",
        "Kafka 幂等键的私有资料，其他用户不可见。",
    ]
    chunks = [
        LibraryChunk(
            document_id=document.id,
            user_id=document.user_id,
            chunk_index=0,
            heading_path="消息队列 > 消费一致性",
            content=content,
            embedding=(
                semantic_vector if index == 1 else far_vector if index == 2 else vector
            ),
            tsv=func.to_tsvector("simple", content),
        )
        for index, (document, content) in enumerate(zip(docs, contents, strict=True))
    ]
    db_session.add_all(chunks)
    await db_session.flush()

    result = await hybrid_search_chunks(
        db_session,
        user_id=user_a.id,
        query_text="Kafka 幂等键",
        query_embedding=vector,
        document_ids=[docs[0].id, docs[1].id, docs[2].id, docs[3].id],
    )

    assert result[0]["id"] == chunks[0].id
    assert result[0]["rrf_score"] > result[1]["rrf_score"]
    assert {row["document_id"] for row in result} == {document.id for document in docs[:3]}
    filtered = await hybrid_search_chunks(
        db_session,
        user_id=user_a.id,
        query_text="Kafka 幂等键",
        query_embedding=vector,
        document_ids=[docs[1].id],
    )
    assert [row["document_id"] for row in filtered] == [docs[1].id]


async def test_document_index_job_persists_chunks_embeddings_and_source(
    db_session, monkeypatch, tmp_path
) -> None:
    import app.services.rag.indexer as indexer

    user = User(email=f"index-{uuid4()}@example.test", password_hash="hash", name="Indexer")
    db_session.add(user)
    await db_session.flush()
    storage = LocalStorageProvider(tmp_path)
    content = (
        "# Kafka\n\n## 幂等消费\n\n"
        + "消费者使用幂等键避免重复写入数据库。\n\n" * 36
    ).encode()
    key = await storage.put(f"users/{user.id}/library/notes.md", content, "text/markdown")
    document = LibraryDocument(
        user_id=user.id,
        folder="project",
        title="Kafka notes.md",
        file_type=".md",
        file_url=key,
        file_size_bytes=len(content),
        parse_status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    await db_session.flush()
    job = AsyncJob(
        user_id=user.id,
        job_type="doc_index",
        status="pending",
        progress=0,
        payload={"document_id": str(document.id)},
    )
    db_session.add(job)
    await db_session.commit()

    monkeypatch.setattr(indexer, "create_storage_provider", lambda: storage)
    monkeypatch.setattr(
        indexer, "create_embedding_provider", lambda: MockEmbeddingProvider(dimensions=1024)
    )
    session_factory = async_sessionmaker(
        bind=db_session.bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    await execute_async_job(job.id, session_factory=session_factory)
    await db_session.refresh(job)
    await db_session.refresh(document)

    chunks = list(
        (
            await db_session.scalars(
                select(LibraryChunk)
                .where(LibraryChunk.document_id == document.id)
                .order_by(LibraryChunk.chunk_index)
            )
        ).all()
    )
    source = await db_session.scalar(
        select(MemorySource).where(
            MemorySource.user_id == user.id,
            MemorySource.source_type == "library_doc",
            MemorySource.ref_id == document.id,
        )
    )

    assert job.status == "succeeded"
    assert job.progress == 100
    assert job.result == {"document_id": str(document.id), "chunk_count": len(chunks)}
    assert document.parse_status == "indexed"
    assert document.chunk_count == len(chunks) >= 2
    assert all(len(chunk.embedding) == 1024 for chunk in chunks)
    assert chunks[0].heading_path == "Kafka > 幂等消费"
    assert source is not None and source.reliability == 0.0


async def test_document_index_job_marks_invalid_document_failed(
    db_session, monkeypatch, tmp_path
) -> None:
    import app.services.rag.indexer as indexer

    user = User(email=f"index-fail-{uuid4()}@example.test", password_hash="hash", name="Indexer")
    db_session.add(user)
    await db_session.flush()
    storage = LocalStorageProvider(tmp_path)
    key = await storage.put(f"users/{user.id}/library/broken.md", b"\xff")
    document = LibraryDocument(
        user_id=user.id,
        folder="notes",
        title="broken.md",
        file_type=".md",
        file_url=key,
        file_size_bytes=1,
        parse_status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    await db_session.flush()
    job = AsyncJob(
        user_id=user.id,
        job_type="doc_index",
        status="pending",
        progress=0,
        payload={"document_id": str(document.id)},
    )
    db_session.add(job)
    await db_session.commit()

    monkeypatch.setattr(indexer, "create_storage_provider", lambda: storage)
    session_factory = async_sessionmaker(
        bind=db_session.bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    await execute_async_job(job.id, session_factory=session_factory)
    await db_session.refresh(job)
    await db_session.refresh(document)

    assert job.status == "failed"
    assert job.error_message == "DocumentParseError: document indexing failed"
    assert document.parse_status == "failed"
    assert document.chunk_count == 0
