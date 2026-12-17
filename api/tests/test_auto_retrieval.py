"""Check what reaches both the model and the client using controlled cosine similarities."""

import json

import pytest
from sqlalchemy import func

from app.api.v1.chat import get_chat_embedding, get_chat_llm
from app.main import app
from app.models.library import LibraryChunk, LibraryDocument
from app.providers.llm import MockLLMProvider
from app.services.rag.retriever import EMBEDDING_DIMENSIONS


def _vector(x, y):
    return [x, y] + [0.0] * (EMBEDDING_DIMENSIONS - 2)


async def _index_notes(db, owner):
    notes = {
        "Redis": ("Redis AOF 把写命令追加到文件末尾。", _vector(1, 0)),
        "Kafka": ("Kafka offset 表示分区内的消息位置。", _vector(0, 1)),
    }
    chunks = {}
    for title, (quote, embedding) in notes.items():
        doc = LibraryDocument(
            user_id=owner.id,
            folder="notes",
            title=title,
            file_type="md",
            file_url=f"notes/{title}.md",
            file_size_bytes=len(quote.encode()),
            parse_status="completed",
            chunk_count=1,
        )
        db.add(doc)
        await db.flush()
        chunk = LibraryChunk(
            document_id=doc.id,
            user_id=owner.id,
            chunk_index=0,
            heading_path=title,
            content=quote,
            embedding=embedding,
            tsv=func.to_tsvector("simple", quote),
        )
        db.add(chunk)
        chunks[title] = chunk
    await db.commit()
    return chunks


@pytest.mark.parametrize(
    ("query", "vector", "explicit", "expected"),
    [
        pytest.param("Redis AOF", (1, 0), False, "Redis", id="both-signals"),
        pytest.param("写入日志如何持久化", (1, 0), False, "Redis", id="semantic-only"),
        pytest.param("Kafka offset", (0, -1), False, "Kafka", id="keyword-only"),
        pytest.param("图的着色问题", (-1, 0), False, None, id="no-match"),
        pytest.param("总结这篇笔记", (-1, 0), True, "Redis", id="explicit-document"),
    ],
)
async def test_chat_only_cites_supported_sources(
    client, db_session, api_user, monkeypatch, query, vector, explicit, expected
):
    class FixedEmbedding:
        async def embed(self, texts):
            return [_vector(*vector) for _ in texts]

    chunks = await _index_notes(db_session, api_user)
    llm = MockLLMProvider()
    monkeypatch.setitem(app.dependency_overrides, get_chat_embedding, FixedEmbedding)
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
    created = await client.post("/api/v1/chat/threads", json={})
    thread_id = created.json()["data"]["thread"]["id"]
    path = f"/api/v1/chat/threads/{thread_id}/messages"
    body = {"content": query, "auto_retrieve": True}
    if explicit:
        body["referenced_doc_ids"] = [str(chunks["Redis"].document_id)]

    response = await client.post(path, json=body)
    assert response.status_code == 200, response.text
    frames = response.text.strip().split("\n\n")
    assert frames[-1].startswith("event: done\n")
    citations = [
        json.loads(frame.split("data: ", 1)[1])
        for frame in frames
        if frame.startswith("event: citation\n")
    ]
    assert [item["title"] for item in citations] == ([expected] if expected else [])
    history = await client.get(path)
    assert history.json()["data"]["items"][-1]["citations_json"] == citations

    prompt = "\n".join(message["content"] for message in llm.requests[0])
    for title, chunk in chunks.items():
        assert (chunk.content in prompt) == (title == expected)
    if expected:
        source = chunks[expected]
        citation = citations[0]
        assert citation["index"] == 1
        assert citation["document_id"] == str(source.document_id)
        assert citation["chunk_id"] == str(source.id)
        assert citation["quote"] == source.content
