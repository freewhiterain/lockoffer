import json
from datetime import datetime
from uuid import uuid4

import pytest

from app.api.v1.chat import get_chat_llm
from app.core.config import get_settings
from app.main import app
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


async def test_chat_requires_an_explicit_valid_public_label(client, conversation):
    headers, url, calls, llm = conversation
    for body in [
        {"content": "/联网找题"},
        {"content": "/联网找题 芯片验证\n我的个人经历"},
        {"content": "/联网找题 abc@example.com"},
        {"content": "/联网找题 芯片验证", "referenced_doc_ids": [str(uuid4())]},
        {"content": "/联网找题 芯片验证", "question_search": {"role_title": "后端"}},
    ]:
        assert (await client.post(url, json=body, headers=headers)).status_code == 400
    local = events(await client.post(url, headers=headers, json={"content": "/找题 芯片验证"}))
    assert local[-1][1]["web_status"] == "not_requested"
    await client.post(url, headers=headers, json={"content": "请解释 /联网找题 这个指令"})
    assert not calls and len(llm.requests) == 1
