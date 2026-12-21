from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import (
    LibraryChunk,
    LibraryDocument,
    MemorySource,
    QuestionBankItem,
    QuestionCandidate,
    User,
)
from app.providers.embedding import MockEmbeddingProvider
from app.providers.question_search import QuestionSearch, SearchUnavailable, WebQuestion
from app.services.interview_engine.question_bank import upsert_question_bank_items

BASE = "/api/v1/interviews/question-bank"
DISCOVER = BASE + "/discover"
ROLE = {"role_title": "高级芯片验证工程师", "allow_web": True}


async def account(client):
    res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{uuid4().hex}@example.com",
            "name": "保密姓名",
            "password": "TestDiscovery123",
            "target_role": "后端研发",
        },
    )
    assert res.status_code == 201
    return {"Authorization": "Bearer " + res.json()["data"]["access_token"]}


@pytest.fixture
def search_log(monkeypatch):
    calls = []

    async def fake_search(self, keyword):
        calls.append(keyword)
        return [
            WebQuestion(q, "芯片验证面经", "https://interview.example.com/qa")
            for q in ("如何计算功能覆盖率？", "如何诊断时序错误？", "如何确认测试场景充分？")
        ]

    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(QuestionSearch, "search", fake_search)
    return calls


async def test_private_inventory_and_explicit_consent_are_owner_only(client, search_log):
    a, b = await account(client), await account(client)
    index = BASE + "/candidates"
    assert (await client.get(index)).status_code == 401
    await client.post(DISCOVER, headers=a, json=ROLE)
    page = (await client.get(index + "?page_size=1", headers=a)).json()["data"]
    assert page["total"] == 3
    [item] = page["items"]
    assert not item["shared"] and "user_id" not in item
    url = f"{index}/{item['source_id']}"
    share = url + "/contribution"
    displayed = {
        "question_text": item["question_text"],
        "url": item["url"],
        "feedback": "incorrect",
    }
    consent = {"enabled": True, "displayed": displayed}
    assert (await client.put(share, headers=b, json=consent)).status_code == 404
    assert (await client.put(share, headers=a, json=consent)).status_code == 409
    await client.put(url + "/feedback", headers=a, json={"feedback": "incorrect"})
    for body in (
        {"enabled": True, "displayed": None},
        {"enabled": True, "displayed": {"feedback": "incorrect"}},
        {**consent, "enabled": 1},
        {**consent, "text": "伪造题目"},
    ):
        assert (await client.put(share, headers=a, json=body)).status_code == 400
    resp = await client.put(share, headers=a, json=consent)
    assert resp.json()["data"]["shared"]

    async def total(headers):
        return (await client.get(index + "?shared_only=true", headers=headers)).json()["data"][
            "total"
        ]

    assert await total(a) == 1 and await total(b) == 0
    await client.put(share, headers=a, json={"enabled": False})
    assert await total(a) == 0
    negative = (await client.get(index + "?feedback=incorrect", headers=a)).json()["data"]
    assert negative["items"][0]["source_id"] == item["source_id"]


async def test_discovery_requires_authenticated_opt_in_and_protects_other_users(
    client, db_session, search_log
):
    assert (await client.post(DISCOVER, json=ROLE)).status_code == 401
    a = await account(client)
    b = await account(client)
    off = await client.post(DISCOVER, headers=a, json={"role_title": "芯片验证工程师"})
    assert off.json()["data"]["web_status"] == "not_requested"
    assert not search_log
    first = (await client.post(DISCOVER, headers=a, json=ROLE)).json()["data"]
    assert first["web_status"] == "searched"
    assert search_log == ["芯片验证"]
    assert len(first["items"]) == 3
    selected = first["items"][-1]
    assert selected["source_type"] == "web"
    assert selected["url"] == "https://interview.example.com/qa"
    assert selected["fetched_at"] and selected["feedback"] is None
    feedback = BASE + "/candidates/" + selected["source_id"] + "/feedback"
    assert (await client.put(feedback, headers=b, json={"feedback": "useful"})).status_code == 404
    assert (await client.put(feedback, headers=a, json={"feedback": "verified"})).status_code == 400
    hidden = (await client.post(DISCOVER, headers=b, json={"role_title": "芯片验证"})).json()
    assert hidden["data"]["items"] == []
    for _ in range(2):
        assert (
            await client.put(feedback, headers=a, json={"feedback": "useful"})
        ).status_code == 200
    cached = (await client.post(DISCOVER, headers=a, json=ROLE)).json()["data"]
    assert cached["web_status"] == "cached"
    assert cached["items"][0]["source_id"] == selected["source_id"]
    assert cached["items"][0]["feedback"] == "useful"
    await client.put(feedback, headers=a, json={"feedback": "incorrect"})
    fewer = (await client.post(DISCOVER, headers=a, json=ROLE)).json()["data"]
    assert len(fewer["items"]) == 2
    assert all(row["source_id"] != selected["source_id"] for row in fewer["items"])
    await client.put(feedback, headers=a, json={"feedback": None})
    restored = (await client.post(DISCOVER, headers=a, json=ROLE)).json()["data"]
    assert len(restored["items"]) == 3
    assert search_log == ["芯片验证"]
    for model in (QuestionBankItem, MemorySource):
        assert await db_session.scalar(select(func.count()).select_from(model)) == 0
    assert await db_session.scalar(select(func.count()).select_from(QuestionCandidate)) == 3


async def test_existing_question_bank_beats_web_but_specialized_titles_are_not_overmatched(
    client, db_session, search_log
):
    auth = await account(client)
    await upsert_question_bank_items(
        db_session,
        [
            {
                "question_text": "React 如何维护各个 Hook 的调用顺序？",
                "topic_key": "react.fiber_hooks",
            },
        ],
        embedding_provider=MockEmbeddingProvider(),
    )
    local = await client.post(
        DISCOVER,
        headers=auth,
        json={
            "role_title": "前端工程师",
            "limit": 1,
            "allow_web": True,
        },
    )
    assert local.json()["data"]["items"][0]["topic_key"] == "react.fiber_hooks"
    assert local.json()["data"]["web_status"] == "covered"
    assert not search_log
    await client.post(
        DISCOVER,
        headers=auth,
        json={
            "role_title": "芯片前端工程师",
            "limit": 1,
            "allow_web": True,
        },
    )
    assert search_log == ["芯片前端"]


async def test_generic_role_balances_topics_and_ignores_mentions_from_other_roles(
    client, db_session, search_log
):
    auth = await account(client)
    await upsert_question_bank_items(
        db_session,
        [
            {"question_text": "如何向前端同事解释 MySQL 的索引失效？", "topic_key": "mysql.index"},
            {
                "question_text": "React 如何维护各个 Hook 的调用顺序？",
                "topic_key": "react.fiber_hooks",
            },
            {
                "question_text": "请解释 React Fiber 的中断恢复机制？",
                "topic_key": "react.fiber_hooks",
            },
            {"question_text": "请解释 Vue 响应式系统如何追踪依赖？", "topic_key": "vue.reactivity"},
        ],
        embedding_provider=MockEmbeddingProvider(),
    )
    res = await client.post(DISCOVER, headers=auth, json={"role_title": "前端", "limit": 2})
    assert {q["topic_key"] for q in res.json()["data"]["items"]} == {
        "react.fiber_hooks",
        "vue.reactivity",
    }


async def test_ascii_role_is_not_covered_by_a_longer_word_in_bank_or_library(
    client, db_session, search_log
):
    auth = await account(client)
    await upsert_question_bank_items(
        db_session,
        [
            {"question_text": "JavaScript 箭头函数如何处理 this？", "topic_key": "js.event_loop"},
        ],
        embedding_provider=MockEmbeddingProvider(),
    )
    user_id = await db_session.scalar(select(User.id))
    doc = LibraryDocument(
        user_id=user_id,
        folder="notes",
        title="JavaScript 专题",
        file_type="md",
        file_url="test",
        file_size_bytes=100,
        parse_status="indexed",
    )
    db_session.add(doc)
    await db_session.flush()
    db_session.add(
        LibraryChunk(
            document_id=doc.id,
            user_id=user_id,
            chunk_index=0,
            content="事件循环有几种队列？",
            embedding=[0.0] * 1024,
            tsv=func.to_tsvector("simple", "test"),
        )
    )
    await db_session.commit()
    for role in ("Java 工程师", "C++ 工程师", "Node.js 工程师"):
        response = await client.post(DISCOVER, headers=auth, json={"role_title": role})
        assert response.json()["data"]["items"] == []
    response = await client.post(DISCOVER, headers=auth, json={"role_title": "javascript"})
    assert len(response.json()["data"]["items"]) == 2


async def test_only_owned_indexed_library_questions_count_as_coverage(
    client, db_session, search_log
):
    a = await account(client)
    owner = await db_session.scalar(select(User.id))
    b = await account(client)
    doc = LibraryDocument(
        user_id=owner,
        folder="notes",
        title="芯片验证复习.md",
        file_type="md",
        file_url="test",
        file_size_bytes=100,
        parse_status="indexed",
    )
    db_session.add(doc)
    await db_session.flush()
    db_session.add(
        LibraryChunk(
            document_id=doc.id,
            user_id=owner,
            chunk_index=0,
            content="如何计算功能覆盖率？",
            embedding=[0.0] * 1024,
            tsv=func.to_tsvector("simple", "test"),
        )
    )
    await db_session.commit()
    mine = (await client.post(DISCOVER, headers=a, json={**ROLE, "limit": 1})).json()["data"]
    assert mine["items"][0]["document_id"] == str(doc.id)
    assert mine["web_status"] == "covered"
    assert not search_log
    more = (await client.post(DISCOVER, headers=a, json=ROLE)).json()["data"]
    assert len(more["items"]) == 3
    assert more["items"][0]["source_type"] == "library_doc"
    assert [r["question_text"] for r in more["items"]].count("如何计算功能覆盖率？") == 1
    assert search_log == ["芯片验证"]
    theirs = (await client.post(DISCOVER, headers=b, json={"role_title": "芯片验证"})).json()[
        "data"
    ]
    assert not theirs["items"]


@pytest.mark.parametrize("status", ["unavailable", "no_match", "disabled"])
async def test_failed_search_is_explicit_and_creates_no_candidate(
    status, client, db_session, monkeypatch
):
    async def fail(self, keyword):
        if status == "unavailable":
            raise SearchUnavailable
        assert status == "no_match"
        return []

    monkeypatch.setattr(QuestionSearch, "search", fail)
    monkeypatch.setattr(
        get_settings(), "question_search_url", "" if status == "disabled" else "http://x"
    )
    auth = await account(client)
    response = await client.post(DISCOVER, headers=auth, json=ROLE)
    assert response.status_code == 200
    assert response.json()["data"]["web_status"] == status
    assert not response.json()["data"]["items"]
    assert not await db_session.scalar(select(QuestionCandidate))
