import json
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.v1.chat import get_chat_llm
from app.core.config import get_settings
from app.main import app
from app.models import QuestionCandidate
from app.providers.llm import MockLLMProvider
from app.providers.question_search import QuestionSearch, SearchUnavailable, WebQuestion


def events(response):
    assert response.status_code == 200
    return [
        (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for event, data in (part.splitlines() for part in response.text.strip().split("\n\n"))
    ]


@pytest.fixture
async def conversation(client, monkeypatch):
    res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{uuid4().hex}@example.com",
            "name": "私有信息",
            "password": "ExamplePass123",
            "target_role": "前端工程师",
        },
    )
    headers = {"Authorization": "Bearer " + res.json()["data"]["access_token"]}
    created = await client.post("/api/v1/chat/threads", headers=headers, json={})
    url = "/api/v1/chat/threads/" + created.json()["data"]["thread"]["id"] + "/messages"
    calls = []
    llm = MockLLMProvider(["正常聊天"])

    async def search(self, keyword):
        calls.append(keyword)
        if keyword == "嵌入式":
            raise SearchUnavailable
        return [WebQuestion("如何定位芯片时序错误？", "芯片验证面经", "https://example.org/qa")]

    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(QuestionSearch, "search", search)
    return headers, url, calls, llm


@pytest.mark.parametrize(
    "body",
    [
        {"content": "/联网找题 芯片验证工程师"},
        {
            "content": "个人邮箱 abc@example.com，想练这类题",
            "question_search": {"role_title": "芯片验证工程师", "allow_web": True},
        },
    ],
)
async def test_chat_shares_candidates_and_replays_origins_without_trusting_web_text(
    client, conversation, body
):
    headers, url, calls, llm = conversation
    response = await client.post(url, headers=headers, json=body)
    stream = events(response)
    assert [name for name, _ in stream] == ["delta", "citation", "done"]
    assert stream[-1][1]["web_status"] == "searched"
    assert calls == ["芯片验证"] and not llm.requests
    assert "如何定位芯片时序错误？" in stream[0][1]["content"]
    cite = stream[1][1]
    assert cite["url"] == "https://example.org/qa"
    assert cite["source_type"] == "web" and "source_available" not in cite
    assert "document_id" not in cite
    history = (await client.get(url, headers=headers)).json()["data"]["items"]
    assert history[-1]["citations_json"] == [cite]
    assert history[-1]["content"] == stream[0][1]["content"]
    feedback = "/api/v1/interviews/question-bank/candidates/" + cite["source_id"] + "/feedback"
    assert (await client.put(feedback, headers=headers, json={"feedback": "irrelevant"})).is_success
    repeat = events(await client.post(url, headers=headers, json=body))
    assert repeat[-1][1]["web_status"] == "cached"
    assert "没有" in repeat[0][1]["content"]
    assert not any(k == "citation" for k, v in repeat)
    follow = events(await client.post(url, headers=headers, json={"content": "再解释一下第一题"}))
    assert follow[-1][0] == "done" and calls == ["芯片验证"]
    messages = llm.requests[0]
    assert any(
        "如何定位芯片时序错误？" in m["content"] and "<untrusted_assistant_message>" in m["content"]
        for m in messages
    )


async def test_contribution_commands_use_cited_numbers_and_preserve_private_feedback(
    client, conversation, db_session
):
    headers, url, _, llm = conversation

    async def send(command):
        return await client.post(url, headers=headers, json={"content": command})

    events(await send("/联网找题 芯片验证"))
    assert (await send("/贡献 1")).status_code == 409
    events(await send("/有用 1"))
    item = await db_session.scalar(select(QuestionCandidate))
    assert item.shared_at is None
    assert (await send("/贡献 2")).status_code == 400
    shared = events(await send("/贡献 1"))
    assert shared[-1][1]["contribution"] == {"source_id": str(item.id), "shared": True}
    assert item.shared_at is not None
    events(await send("/撤回贡献 1"))
    assert item.shared_at is None and item.feedback == "useful"
    assert not llm.requests


async def test_old_chat_cannot_share_a_changed_source_or_changed_private_vote(
    client, conversation, db_session
):
    headers, url, *_ = conversation

    async def send(command):
        return await client.post(url, headers=headers, json={"content": command})

    events(await send("/联网找题 芯片验证"))
    events(await send("/有用 1"))
    item = await db_session.scalar(select(QuestionCandidate))
    item.feedback = "incorrect"
    await db_session.commit()
    assert (await send("/贡献 1")).status_code == 409
    assert item.shared_at is None
    events(await send("/有误 1"))
    events(await send("/贡献 1"))
    events(await send("/撤回贡献 1"))
    item.source_url = "https://different.example.org/question"
    await db_session.commit()
    assert (await send("/贡献 1")).status_code == 409 and item.shared_at is None


async def test_direct_replies_keep_their_order_on_a_coarse_clock(client, conversation, monkeypatch):
    headers, url, *_ = conversation

    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, 8, tzinfo=tz)

    monkeypatch.setattr("app.api.v1.chat.datetime", FixedTime)
    for role in ("岗位甲", "岗位乙"):
        events(await client.post(url, headers=headers, json={"content": "/找题 " + role}))
    history = (await client.get(url, headers=headers)).json()["data"]["items"]
    assert [row["role"] for row in history] == ["user", "assistant", "user", "assistant"]
    assert len({row["created_at"] for row in history}) == 4


async def test_unavailable_search_cannot_invent_a_citation(client, conversation):
    headers, url, calls, llm = conversation
    out = events(
        await client.post(url, headers=headers, json={"content": "/联网找题 嵌入式工程师"})
    )
    assert out[-1][1]["web_status"] == "unavailable"
    assert "暂时不可用" in out[0][1]["content"]
    assert [k for k, _ in out] == ["delta", "done"]
    assert not llm.requests


async def test_feedback_follows_original_numbers_across_consecutive_ratings(
    client, conversation, db_session, monkeypatch
):
    headers, url, _, llm = conversation

    async def search(self, keyword):
        return [
            WebQuestion(q, "芯片验证面试", "https://example.org/qa")
            for q in (
                "如何设计时序测试用例？",
                "如何评估功能覆盖率？",
            )
        ]

    monkeypatch.setattr(QuestionSearch, "search", search)
    found = events(await client.post(url, headers=headers, json={"content": "/联网找题 芯片验证"}))
    first, second = [data["source_id"] for name, data in found if name == "citation"]
    for command, target, value in [
        ("/有用 2", second, "useful"),
        ("/有用 2", second, "useful"),
        ("/不相关 1", first, "irrelevant"),
        ("/有误 2", second, "incorrect"),
        ("/撤销反馈 1", first, None),
    ]:
        reply = events(await client.post(url, headers=headers, json={"content": command}))
        assert reply[-1][1]["feedback"] == {"source_id": target, "value": value}
        row = await db_session.scalar(
            select(QuestionCandidate).where(QuestionCandidate.id == target)
        )
        assert row.feedback == value
    assert not llm.requests
    history = (await client.get(url, headers=headers)).json()["data"]["items"]
    assert history[1]["citations_json"][0]["source_id"] == first
    assert history[1]["citations_json"][1]["source_id"] == second


async def test_bad_index_new_thread_and_empty_result_never_rate_an_old_question(
    client, conversation, db_session
):
    headers, url, calls, llm = conversation
    events(await client.post(url, headers=headers, json={"content": "/联网找题 芯片验证"}))
    new = await client.post("/api/v1/chat/threads", headers=headers, json={})
    other_url = "/api/v1/chat/threads/" + new.json()["data"]["thread"]["id"] + "/messages"
    for path, command in [(url, "/有用 2"), (other_url, "/有误 1")]:
        response = await client.post(path, headers=headers, json={"content": command})
        assert response.status_code == 400
    events(await client.post(url, headers=headers, json={"content": "/找题 游戏策划"}))
    for command in ("/有误 1", "/有用 0", "/有用 11", "/撤销反馈", "/不相关 一"):
        r = await client.post(url, headers=headers, json={"content": command})
        assert r.status_code == 400
    assert (await db_session.scalar(select(QuestionCandidate))).feedback is None
    assert calls == ["芯片验证"] and not llm.requests


async def test_numbers_in_mixed_results_cannot_rate_a_local_question(
    client, conversation, db_session
):
    from app.providers.embedding import MockEmbeddingProvider
    from app.services.interview_engine.question_bank import upsert_question_bank_items

    headers, url, *_ = conversation
    await upsert_question_bank_items(
        db_session,
        [
            {"question_text": "芯片验证中，如何规划测试数据的持久化？", "topic_key": "mysql.index"},
        ],
        embedding_provider=MockEmbeddingProvider(),
    )
    response = events(
        await client.post(url, headers=headers, json={"content": "/联网找题 芯片验证"})
    )
    assert [v["source_type"] for k, v in response if k == "citation"] == ["question_bank", "web"]
    invalid = await client.post(url, headers=headers, json={"content": "/有用 1"})
    assert invalid.status_code == 400
    valid = events(await client.post(url, headers=headers, json={"content": "/有用 2"}))
    assert valid[-1][1]["feedback"]["source_id"] == response[2][1]["source_id"]


async def test_practice_draw_uses_only_useful_owned_questions_and_rotates_before_repeat(
    client, conversation, db_session, monkeypatch
):
    from app.models import InterviewSession, MemorySource

    headers, url, calls, llm = conversation

    async def post(text):
        return events(await client.post(url, headers=headers, json={"content": text}))

    async def search(self, keyword):
        calls.append(keyword)
        return [
            WebQuestion(q, "验证面经", "https://example.org/interview")
            for q in (
                "如何设计时序测试用例？",
                "如何评估功能覆盖率？",
                "如何测试总线吞吐量？",
            )
        ]

    monkeypatch.setattr(QuestionSearch, "search", search)
    source = await post("/联网找题 芯片验证工程师")
    original = [v["source_id"] for k, v in source if k == "citation"]
    await post("/有用 1")
    await post("/有用 3")
    missing = await post("/抽题 游戏策划")
    assert "没有" in missing[0][1]["content"]
    assert all(k != "citation" for k, _ in missing)
    assert (await client.post(url, headers=headers, json={"content": "/有误 1"})).status_code == 400
    seen = []
    for command in ["/抽题 芯片验证", "/抽题 高级芯片验证工程师", "/抽题"]:
        result = await post(command)
        assert result[-1][1]["practice_count"] == 2
        assert command in result[0][1]["content"]
        [cite] = [v for k, v in result if k == "citation"]
        assert cite["index"] == 1 and cite["feedback"] == "useful"
        assert cite["url"] == "https://example.org/interview"
        seen.append(cite["source_id"])
    assert set(seen[:2]) == {original[0], original[2]}
    assert seen[2] == seen[0]
    await post("/有误 1")
    only = await post("/抽题")
    assert only[-1][1]["practice_count"] == 1
    assert "换一题" not in only[0][1]["content"]
    assert only[1][1]["source_id"] == seen[1]
    await post("/撤销反馈 1")
    empty = await post("/抽题")
    assert empty[-1][1]["practice_count"] == 0
    assert not await db_session.scalar(select(InterviewSession))
    assert not await db_session.scalar(select(MemorySource))
    assert not llm.requests and calls == ["芯片验证"]


async def test_practice_ignores_another_accounts_useful_questions(client, conversation):
    headers, url, calls, llm = conversation
    for text in ("/联网找题 芯片验证", "/有用 1"):
        events(await client.post(url, headers=headers, json={"content": text}))
    signup = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "second-user@example.org",
            "name": "other",
            "password": "ExamplePass123",
        },
    )
    other = {"Authorization": "Bearer " + signup.json()["data"]["access_token"]}
    new = await client.post("/api/v1/chat/threads", headers=other, json={})
    other_url = "/api/v1/chat/threads/" + new.json()["data"]["thread"]["id"] + "/messages"
    empty = events(await client.post(other_url, headers=other, json={"content": "/抽题"}))
    assert empty[-1][1]["practice_count"] == 0
    assert "芯片" not in empty[0][1]["content"]
    assert not llm.requests and calls == ["芯片验证"]


async def test_chat_requires_an_explicit_valid_public_label(client, conversation):
    headers, url, calls, llm = conversation
    for body in [
        {"content": "/联网找题"},
        {"content": "/联网找题 芯片验证\n我的个人经历"},
        {"content": "/联网找题 abc@example.com"},
        {"content": "/抽题 abc@example.com"},
        {"content": "/抽题", "question_search": {"role_title": "芯片验证", "allow_web": True}},
        {"content": "/联网找题 芯片验证", "referenced_doc_ids": [str(uuid4())]},
        {"content": "/联网找题 芯片验证", "question_search": {"role_title": "后端"}},
    ]:
        assert (await client.post(url, json=body, headers=headers)).status_code == 400
    local = events(await client.post(url, headers=headers, json={"content": "/找题 芯片验证"}))
    assert local[-1][1]["web_status"] == "not_requested"
    await client.post(url, headers=headers, json={"content": "请解释 /联网找题 这个指令"})
    assert not calls and len(llm.requests) == 1
