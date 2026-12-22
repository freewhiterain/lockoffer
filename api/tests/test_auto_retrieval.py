"""Check what reaches both the model and the client using controlled cosine similarities."""

import json
from uuid import UUID

import pytest
from sqlalchemy import func

from app.api.v1.chat import get_chat_embedding, get_chat_llm
from app.main import app
from app.models.library import ChatMessage, LibraryChunk, LibraryDocument
from app.providers.llm import MockLLMProvider
from app.services.rag.citations import answer_citations
from app.services.rag.retriever import EMBEDDING_DIMENSIONS


def _vector(x, y):
    return [x, y] + [0.0] * (EMBEDDING_DIMENSIONS - 2)


def _citations(response):
    assert response.status_code == 200, response.text
    frames = response.text.strip().split("\n\n")
    assert frames[-1].startswith("event: done\n")
    return [
        json.loads(frame.split("data: ", 1)[1])
        for frame in frames
        if frame.startswith("event: citation\n")
    ]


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
    llm = MockLLMProvider([f"{chunks[expected].content} [1]" if expected else "资料未说明"])
    monkeypatch.setitem(app.dependency_overrides, get_chat_embedding, FixedEmbedding)
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
    created = await client.post("/api/v1/chat/threads", json={})
    thread_id = created.json()["data"]["thread"]["id"]
    path = f"/api/v1/chat/threads/{thread_id}/messages"
    body = {"content": query, "auto_retrieve": True}
    if explicit:
        body["referenced_doc_ids"] = [str(chunks["Redis"].document_id)]

    response = await client.post(path, json=body)
    citations = _citations(response)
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


@pytest.mark.parametrize(
    ("answer", "indices"),
    [
        ("资料未说明", []),
        ("资料未说明。[1]", []),
        ("资料中未说明，无法确定。[1]", []),
        ("资料未说明版本。[1] 资料未说明发布日期。[2]", []),
        ("资料未说明版本。[1] Kafka 记录位置。[2]", [2]),
        ("Kafka 记录位置。[2] 资料未说明版本。[1]", [2]),
        ("这是一条通用建议，不依赖参考资料。", []),
        ("编号错误 [0] [3] [01]", []),
        ("Kafka offset 表示分区内的消息位置。[2] 再次引用 [2]。", [2]),
        ("Redis 追加写入 [1]。Kafka 记录位置 [2]。", [1, 2]),
    ],
)
async def test_only_references_in_the_answer_are_stored_and_streamed(
    client, db_session, api_user, monkeypatch, answer, indices
):
    class RedisFirst:
        async def embed(self, texts):
            return [_vector(1, 0) for _ in texts]

    chunks = await _index_notes(db_session, api_user)
    llm = MockLLMProvider([answer])
    monkeypatch.setitem(app.dependency_overrides, get_chat_embedding, RedisFirst)
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
    created = await client.post("/api/v1/chat/threads", json={})
    thread_id = created.json()["data"]["thread"]["id"]
    path = f"/api/v1/chat/threads/{thread_id}/messages"
    ids = [str(chunk.document_id) for chunk in chunks.values()]
    response = await client.post(path, json={"content": "问答", "referenced_doc_ids": ids})
    citations = _citations(response)
    prompt = "\n".join(message["content"] for message in llm.requests[0])
    assert all(chunk.content in prompt for chunk in chunks.values())
    assert [c["index"] for c in citations] == indices
    assert [c["document_id"] for c in citations] == [ids[i - 1] for i in indices]
    user, assistant = (await client.get(path)).json()["data"]["items"]
    assert user["referenced_doc_ids"] == ids
    assert assistant["content"] == answer
    assert assistant["citations_json"] == citations
    stored = await db_session.get(ChatMessage, UUID(assistant["id"]))
    assert [c["index"] for c in stored.citations_json] == indices


@pytest.mark.parametrize(
    "answer", ["Kafka 记录分区内的消息位置。[2]", "资料未说明。[1] Kafka 记录位置。[2]"]
)
async def test_replay_filters_old_retrieval_candidates_without_rewriting_them(
    client, db_session, api_user, answer
):
    chunks = await _index_notes(db_session, api_user)
    created = await client.post("/api/v1/chat/threads", json={})
    thread_id = created.json()["data"]["thread"]["id"]
    candidates = [
        {
            "source_type": "library_doc",
            "index": i,
            "document_id": str(chunk.document_id),
            "chunk_id": str(chunk.id),
            "quote": chunk.content,
        }
        for i, chunk in enumerate(chunks.values(), 1)
    ]
    old = ChatMessage(
        thread_id=UUID(thread_id),
        role="assistant",
        content=answer,
        citations_json=candidates,
    )
    db_session.add(old)
    await db_session.commit()
    history = await client.get(f"/api/v1/chat/threads/{thread_id}/messages")
    [assistant] = history.json()["data"]["items"]
    assert assistant["citations_json"] == [{**candidates[1], "source_available": True}]
    await db_session.refresh(old)
    assert old.citations_json == candidates


@pytest.mark.parametrize(
    "text",
    [
        "示例 `arr[1]` 和 `` `array[1]` ``。",
        "~~~python\narray[1]\n~~~",
        "```python\narray[1]\n```",
        "    array[1]",
        r"转义 \[1] 和 \[1\]。",
        "链接 [1](https://example.org) 和 ![1](image.png)。",
        "链接 [1]。\n\n[1]: https://example.org",
        "链接 [1][ref]。\n\n[REF]: https://example.org",
        "无效编号 [0] [9] [10] [0001]。",
    ],
)
def test_only_prose_markers_resolve_to_sources(text):
    candidates = [{"source_type": "library_doc", "index": n} for n in (1, 2)]
    assert answer_citations(f"{text}\n实际结论。[2]", candidates) == [candidates[1]]


def test_question_lists_keep_their_own_numbering():
    questions = [
        {"source_type": "library_doc", "index": 1, "is_question": True},
        {"source_type": "web", "index": 2, "is_question": True},
    ]
    assert answer_citations("练习题", questions) == questions


def test_repeat_indices_and_mixed_answers():
    item = {"source_type": "library_doc", "index": 2}
    assert answer_citations("资料未说明温度。潮位为蓝色。[2][2]", [item, item]) == [item]
    assert answer_citations("潮位为蓝色。[2] 温度未说明。", [item]) == [item]
    assert answer_citations("提供的资料中没有提及安全温度。[2]", [item]) == []
    assert answer_citations("资料不足，无法确定。[2]", [item]) == []
    assert answer_citations("**资料未说明** [2]。", [item]) == []
    assert answer_citations("`everysec` [2]", [item]) == [item]
    assert answer_citations("[2]", [item]) == []


@pytest.mark.parametrize(
    ("answer", "indices"),
    [
        ("资料未说明。[1] [2]。", []),
        ("**资料未说明** [1][2]；文档里没有提及版本 [2]。", []),
        ("资料未说明版本[1]，但可以追加写入[2]。", [2]),
        ("资料没有说明版本。[1]\n\n`everysec` [2]", [2]),
        ("资料未说明版本[1]。追加写入[1][2]。", [1, 2]),
        ("没有提供参数时，采用默认值 [1]。", [1]),
    ],
)
def test_citations_follow_their_own_claim(answer, indices):
    candidates = [{"source_type": "library_doc", "index": n} for n in (1, 2)]
    assert [c["index"] for c in answer_citations(answer, candidates)] == indices
