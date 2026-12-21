"""What the user can replay and what we send to the provider have different lifetimes."""

import json
from uuid import UUID

import pytest
from sqlalchemy import func

from app.api.v1.chat import get_chat_embedding, get_chat_llm
from app.main import app
from app.models import ChatMessage, LibraryChunk, LibraryDocument

VECTOR = [1.0] + [0.0] * 1023


class Embedding:
    async def embed(self, texts):
        return [VECTOR]


@pytest.fixture
async def dialogue(db_session, client, api_user, monkeypatch):
    doc = LibraryDocument(
        user_id=api_user.id,
        folder="notes",
        title="冷链",
        file_type="md",
        file_url="notes/chain.md",
        file_size_bytes=45,
        parse_status="indexed",
        chunk_count=1,
    )
    db_session.add(doc)
    await db_session.flush()
    text = "仓库代号 MICA472，静置 37 分钟"
    chunk = LibraryChunk(
        document_id=doc.id,
        user_id=api_user.id,
        chunk_index=0,
        content=text,
        embedding=VECTOR,
        tsv=func.to_tsvector("simple", text),
    )
    db_session.add(chunk)
    await db_session.commit()
    monkeypatch.setitem(app.dependency_overrides, get_chat_embedding, Embedding)
    thread_id = (await client.post("/api/v1/chat/threads", json={})).json()["data"]["thread"]["id"]
    return f"/api/v1/chat/threads/{thread_id}/messages", doc, chunk


def references(response):
    assert response.status_code == 200 and "event: done" in response.text
    return [
        json.loads(item.split("data: ")[1])
        for item in response.text.split("\n\n")
        if item.startswith("event: citation")
    ]


async def test_index_replacement_during_stream_keeps_snapshot_without_dead_link(
    dialogue, client, db_session, monkeypatch
):
    path, doc, chunk = dialogue

    class Reindex:
        async def stream(self, messages, *, model):
            yield "代号 MICA472 [1]"
            await db_session.delete(chunk)
            db_session.add(
                LibraryChunk(
                    document_id=doc.id,
                    user_id=doc.user_id,
                    chunk_index=0,
                    content="新版",
                    embedding=VECTOR,
                    tsv=func.to_tsvector("simple", "新版"),
                )
            )
            await db_session.commit()

    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, Reindex)
    [source] = references(
        await client.post(path, json={"content": "仓库代号", "auto_retrieve": True})
    )
    assert source["chunk_id"] == str(chunk.id) and source["source_available"] is False
    assert source["quote"] == chunk.content
    items = (await client.get(path)).json()["data"]["items"]
    assert items[-1]["citations_json"] == [source]


@pytest.mark.parametrize("state", ["wrong-document", "wrong-owner", "malformed", "pending"])
async def test_a_live_document_does_not_imply_a_live_quote(dialogue, client, db_session, state):
    path, doc, chunk = dialogue
    citation = {
        "index": 1,
        "document_id": str(doc.id),
        "chunk_id": str(chunk.id),
        "source_type": "library_doc",
    }
    if state == "wrong-document":
        other = LibraryDocument(
            user_id=doc.user_id,
            folder="notes",
            title="另一份",
            file_type="md",
            file_url="other.md",
            file_size_bytes=12,
            parse_status="indexed",
        )
        db_session.add(other)
        await db_session.flush()
        citation["document_id"] = str(other.id)
    elif state == "wrong-owner":
        chunk.user_id = None
    elif state == "malformed":
        citation["chunk_id"] = "invalid"
    else:
        doc.parse_status = "pending"
    db_session.add(
        ChatMessage(
            thread_id=UUID(path.split("/")[-2]),
            role="assistant",
            content="旧答案 [1]",
            citations_json=[citation],
        )
    )
    await db_session.commit()
    [reply] = (await client.get(path)).json()["data"]["items"]
    assert reply["citations_json"] == [{**citation, "source_available": False}]
