from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import create_token
from app.models import (
    InterviewSession,
    LibraryChunk,
    LibraryDocument,
    MemorySource,
    QuestionBankItem,
    QuestionCandidate,
    QuestionReview,
    User,
)
from app.providers.embedding import MockEmbeddingProvider
from app.providers.question_search import QuestionSearch, WebQuestion, fingerprint
from app.services.interview_engine.candidate_store import save_candidates
from app.services.interview_engine.question_bank import upsert_question_bank_items

DISCOVER = "/api/v1/interviews/question-bank/discover"
ROLE = "资深 FPGA 工程师"
ORIGINAL = "如何判断跨时钟域的传输是否正确？"
PRACTICE = "两个异步时钟域交互时，如何确保短脉冲不会丢失？"
APPROVED = "采样日志持续写入时，如何设计合适的联合索引？"
SOURCE = "如何设计日志查询的索引？"


@pytest.fixture
async def account(db_session):
    user = User(email=f"{uuid4()}@example.org", name="测试", password_hash="test")
    db_session.add(user)
    await db_session.flush()
    token = create_token(str(user.id), token_type="access", settings=get_settings())
    return user.id, {"Authorization": f"Bearer {token}"}


def practice():
    return QuestionReview(
        decision="practice",
        fingerprint=fingerprint(ORIGINAL),
        practice_text=PRACTICE,
        published_fingerprint=fingerprint(PRACTICE),
        role_key="fpga",
        reason="内部审核备注",
        signals={"votes": 5, "domains": ["private.example.org"]},
    )


async def approved(db):
    await upsert_question_bank_items(
        db,
        [{"question_text": APPROVED, "topic_key": "mysql.index"}],
        embedding_provider=MockEmbeddingProvider(),
    )
    item = await db.scalar(select(QuestionBankItem))
    db.add(
        QuestionReview(
            decision="approve",
            fingerprint=fingerprint(SOURCE),
            published_fingerprint=fingerprint(APPROVED),
            role_key="fpga",
            bank_question_id=item.id,
            reason="内部审核备注",
            signals={"votes": 3},
        )
    )
    return item


async def test_exact_reviewed_role_matches_only_active_questions_and_hides_rejections(
    account, db_session, client
):
    _, headers = account
    item = await approved(db_session)
    db_session.add(
        QuestionReview(
            decision="reject",
            fingerprint=fingerprint("FPGA 工程师如何准备校招笔试？"),
            reason="职业建议",
            signals={},
        )
    )
    await db_session.commit()

    async def lookup(role):
        response = await client.post(DISCOVER, headers=headers, json={"role_title": role})
        assert response.status_code == 200
        return response.json()["data"]["items"]

    [row] = await lookup(ROLE)
    assert row["source_type"] == "question_bank"
    assert row["source_id"] == str(item.id)
    assert row["topic_key"] == "mysql.index"
    assert not await lookup("FPGA验证工程师")
    assert await lookup("MySQL") == [row]
    item.is_active = False
    await db_session.commit()
    assert not await lookup(ROLE)
    assert not await lookup("MySQL")


async def test_reviewed_practice_supplements_but_does_not_displace_library_or_bank(
    account, db_session, client
):
    user_id, headers = account
    await approved(db_session)
    doc = LibraryDocument(
        user_id=user_id,
        title="FPGA 资料",
        folder="notes",
        file_type="md",
        file_url="test",
        file_size_bytes=100,
        parse_status="indexed",
    )
    db_session.add_all([doc, practice()])
    await db_session.flush()
    db_session.add(
        LibraryChunk(
            document_id=doc.id,
            user_id=user_id,
            chunk_index=0,
            content="如何验证时序是否收敛？",
            embedding=[0.0] * 1024,
            tsv=func.to_tsvector("simple", "test"),
        )
    )
    await db_session.commit()
    expected = ["question_bank", "library_doc", "reviewed_practice"]
    for limit in (2, 3):
        response = await client.post(
            DISCOVER, headers=headers, json={"role_title": ROLE, "limit": limit}
        )
        data = response.json()["data"]
        assert data["web_status"] == "covered"
        assert [q["source_type"] for q in data["items"]] == expected[:limit]


@pytest.mark.parametrize("cached", [False, True])
async def test_revisions_replace_raw_prompts_in_cached_and_fresh_web_results(
    account, db_session, client, monkeypatch, cached
):
    user_id, headers = account
    await approved(db_session)
    db_session.add(practice())
    another = "如何规划流水线的级数？"
    candidates = [
        WebQuestion(q, "面经", "https://example.com/qa")
        for q in (ORIGINAL, SOURCE, APPROVED, PRACTICE, another)
    ]
    if cached:
        await save_candidates(
            db_session,
            user_id=user_id,
            role_key="fpga",
            now=datetime.now(UTC),
            candidates=candidates,
        )
    await db_session.commit()

    async def search(self, keyword):
        assert not cached
        return candidates

    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(QuestionSearch, "search", search)
    response = await client.post(
        DISCOVER, headers=headers, json={"role_title": ROLE, "allow_web": True}
    )
    data = response.json()["data"]
    assert [q["question_text"] for q in data["items"]] == [APPROVED, PRACTICE, another]
    assert data["web_status"] == ("cached" if cached else "searched")
    assert await db_session.scalar(select(func.count(QuestionCandidate.id))) == (5 if cached else 1)


async def test_chat_practice_has_no_vote_or_grading_metadata(account, db_session, client):
    _, headers = account
    db_session.add(practice())
    await db_session.commit()
    other = await client.post(DISCOVER, headers=headers, json={"role_title": "FPGA驱动"})
    assert not other.json()["data"]["items"]
    created = await client.post("/api/v1/chat/threads", headers=headers, json={})
    url = "/api/v1/chat/threads/" + created.json()["data"]["thread"]["id"] + "/messages"
    reply = await client.post(url, headers=headers, json={"content": "/找题 " + ROLE})
    assert reply.status_code == 200
    assert "仅供练习" in reply.text and "不计分" in reply.text
    history = (await client.get(url, headers=headers)).json()["data"]["items"]
    [cite] = history[-1]["citations_json"]
    assert cite["source_type"] == "reviewed_practice"
    assert cite["quote"] == PRACTICE
    assert set(cite) == {"index", "source_type", "source_id", "title", "quote", "is_question"}
    for private in [ORIGINAL, "内部审核备注", "private.example.org", "votes", "role_key"]:
        assert private not in reply.text
    for text in ("/有用 1", "/贡献 1"):
        assert (await client.post(url, headers=headers, json={"content": text})).status_code == 400
    for table in (QuestionCandidate, QuestionBankItem, InterviewSession, MemorySource):
        assert not await db_session.scalar(select(table))


@pytest.mark.parametrize("cached", [True, False])
async def test_rejected_prompts_cannot_return_as_web_suggestions(
    account, db_session, client, monkeypatch, cached
):
    user_id, headers = account
    db_session.add(
        QuestionReview(
            decision="reject", fingerprint=fingerprint(ORIGINAL), reason="仅审核人可见", signals={}
        )
    )
    candidates = [
        WebQuestion(q, "FPGA面试", "https://example.org/qa")
        for q in (ORIGINAL, "请问" + ORIGINAL, "你能分享一下你的想法吗？", APPROVED)
    ]
    if cached:
        await save_candidates(
            db_session,
            user_id=user_id,
            role_key="fpga",
            now=datetime.now(UTC),
            candidates=candidates,
        )
    await db_session.commit()

    async def search(self, keyword):
        assert not cached
        return candidates

    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(QuestionSearch, "search", search)
    response = await client.post(
        DISCOVER, headers=headers, json={"role_title": ROLE, "allow_web": True}
    )
    assert [q["question_text"] for q in response.json()["data"]["items"]] == [APPROVED]
    assert "仅审核人可见" not in response.text
    assert await db_session.scalar(select(func.count(QuestionCandidate.id))) == (4 if cached else 1)


async def test_same_prompt_with_polite_leadin_respects_feedback_per_user(
    account, db_session, client, api_user
):
    user_id, headers = account
    candidates = [
        WebQuestion(q, "FPGA面试", "https://example.org/qa") for q in (ORIGINAL, "请问" + ORIGINAL)
    ]
    for uid in (user_id, api_user.id):
        await save_candidates(
            db_session, user_id=uid, role_key="fpga", now=datetime.now(UTC), candidates=candidates
        )
    await db_session.commit()

    async def discover(auth):
        response = await client.post(DISCOVER, headers=auth, json={"role_title": ROLE})
        return response.json()["data"]["items"]

    [first] = await discover(headers)
    route = f"/api/v1/interviews/question-bank/candidates/{first['source_id']}/feedback"
    assert (
        await client.put(route, headers=headers, json={"feedback": "incorrect"})
    ).status_code == 200
    assert not await discover(headers)
    [other] = await discover({})
    assert other["source_id"] != first["source_id"]
    assert (await client.put(route, headers=headers, json={"feedback": None})).status_code == 200
    assert await discover(headers) == [first]
