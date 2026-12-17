"""Run the public library importer with its own sessions on a disposable schema."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import LibraryChunk, LibraryDocument
from app.providers.embedding import MockEmbeddingProvider
from app.scripts import ingest_public_library as ingest


@pytest.fixture
def sessions(test_engine, monkeypatch):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    monkeypatch.setattr(ingest, "AsyncSessionLocal", factory)
    monkeypatch.setattr(ingest, "create_embedding_provider", MockEmbeddingProvider)
    return factory


async def test_first_usable_document_reserves_url_across_imports(sessions):
    records = [
        {"file_url": "empty", "content": "   "},
        {"file_url": "notes", "content": ""},
        {"file_url": "notes", "content": "# 缓存\n缓存与数据库的一致性。"},
        {"file_url": "notes", "content": "不应覆盖第一份有效内容。"},
    ]
    assert await ingest.ingest_jsonl_records(records) == (1, 1)
    assert await ingest.ingest_jsonl_records(records) == (0, 0)
    async with sessions() as db:
        doc = (await db.scalars(select(LibraryDocument))).one()
        chunk = (await db.scalars(select(LibraryChunk))).one()
        assert doc.file_url == "notes" and doc.chunk_count == 1
        assert doc.visibility == chunk.visibility == "system"
        assert chunk.document_id == doc.id and chunk.heading_path == "缓存"
        assert chunk.content == "缓存与数据库的一致性。"


async def test_vector_count_mismatch_rolls_back_all_staged_documents(sessions, monkeypatch):
    original = {"file_url": "original", "content": "已提交的内容。"}
    assert await ingest.ingest_jsonl_records([original]) == (1, 1)

    class IncompleteEmbeddings(MockEmbeddingProvider):
        async def embed(self, texts):
            if texts == ["第二篇。"]:
                return []
            return await super().embed(texts)

    monkeypatch.setattr(ingest, "create_embedding_provider", IncompleteEmbeddings)
    records = [
        {"file_url": "first", "content": "第一篇。"},
        {"file_url": "second", "content": "第二篇。"},
    ]
    with pytest.raises(ValueError):
        await ingest.ingest_jsonl_records(records, embed_batch_size=1)

    async with sessions() as db:
        assert (await db.scalars(select(LibraryDocument.file_url))).all() == ["original"]
        assert (await db.scalars(select(LibraryChunk.content))).all() == [original["content"]]
