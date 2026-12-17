"""Exercise normal HTTP failures separately from failures after SSE has started."""

import json
from uuid import uuid4

import httpx
import pytest

from app.api.v1.chat import get_chat_embedding, get_chat_llm
from app.core.responses import APIError
from app.main import app
from app.models import ChatMessage
from app.providers.llm import MockLLMProvider, OpenAICompatibleProvider
from app.services import chat_context


@pytest.fixture
async def thread(client, api_user):
    response = await client.post("/api/v1/chat/threads", json={})
    assert response.status_code == 201
    return f"/api/v1/chat/threads/{response.json()['data']['thread']['id']}/messages"


def _events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for event, data in (frame.splitlines() for frame in response.text.strip().split("\n\n"))
    ]


async def _history(client, thread):
    response = await client.get(thread)
    assert response.status_code == 200
    return [(m["role"], m["content"]) for m in response.json()["data"]["items"]]


async def test_thread_suggestions_failure_does_not_create_a_duplicate_on_retry(
    client, api_user, db_session, monkeypatch
):
    async def unavailable(db, user_id):
        raise APIError(503, 50301, "无法获取建议")

    url = "/api/v1/chat/threads"
    body = {"title": "模拟面试"}
    with monkeypatch.context() as patch:
        patch.setattr(chat_context, "open_memory_issues", unavailable)
        failed = await client.post(url, json=body)
    assert failed.status_code == 503
    # The test client reuses its session. Discard any uncommitted work like a real request.
    await db_session.rollback()
    assert (await client.get(url)).json()["data"] == []

    retry = await client.post(url, json=body)
    assert retry.status_code == 201
    result = retry.json()["data"]
    assert result["suggestions"]
    assert (await client.get(url)).json()["data"] == [result["thread"]]


@pytest.mark.parametrize("failure", ["timeout", "empty", "wrong-size", "non-finite"])
async def test_failed_retrieval_does_not_duplicate_a_retried_message(
    client, thread, monkeypatch, failure
):
    class BadEmbedding:
        async def embed(self, texts):
            if failure == "timeout":
                raise httpx.ReadTimeout("internal provider detail")
            if failure == "empty":
                return []
            if failure == "wrong-size":
                return [[0.1, 0.2]]
            return [[float("nan")] * 1024]

    llm = MockLLMProvider(["答复"])
    monkeypatch.setitem(app.dependency_overrides, get_chat_embedding, BadEmbedding)
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
    response = await client.post(thread, json={"content": "解释缓存", "auto_retrieve": True})
    assert response.status_code == 503
    assert response.json()["code"] == 50301
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert "internal provider detail" not in response.text
    assert not llm.requests
    assert await _history(client, thread) == []
    retried = await client.post(thread, json={"content": "解释缓存"})
    assert _events(retried)[-1][0] == "done"
    assert await _history(client, thread) == [("user", "解释缓存"), ("assistant", "答复")]


@pytest.mark.parametrize("fault", ["before", "midway", "empty", "blank"])
async def test_stream_failure_never_completes_or_saves_a_partial_reply(
    client, thread, monkeypatch, fault
):
    class Interrupted:
        async def stream(self, messages, **kwargs):
            if fault == "midway":
                yield "只有前半段"
            if fault in {"before", "midway"}:
                raise httpx.ReadError("private transport details")
            yield "" if fault == "empty" else "  "

    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, Interrupted)
    response = await client.post(thread, json={"content": "介绍索引"})
    events = _events(response)
    assert events[-1][0] == "error" and events[-1][1]["code"] == 50001
    assert all(kind == "delta" for kind, _ in events[:-1])
    assert "private transport details" not in response.text
    if fault == "midway":
        assert events[0] == ("delta", {"content": "只有前半段"})
    assert await _history(client, thread) == [("user", "介绍索引")]


@pytest.mark.parametrize(
    ("ending", "complete"),
    [
        ("", False),
        ('data: {"error":{"message":"internal detail"}}\n\ndata: [DONE]', False),
        ('data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\ndata: [DONE]', False),
        ('data: {"choices":[{"finish_reason":"content_filter"}]}', False),
        ('data: {"choices":[{"delta":{"content":123}}]}\n\ndata: [DONE]', False),
        ('data: {"choices":[{"delta":{},"finish_reason":"stop"}]}', True),
        ('data: {"choices":[],"usage":{"total_tokens":42}}\n\ndata: [DONE]', True),
    ],
    ids=["eof", "upstream-error", "length", "filtered", "invalid-delta", "stop", "usage"],
)
async def test_only_complete_upstream_streams_are_saved(
    client, thread, monkeypatch, ending, complete
):
    wire = (
        ': keep-alive\n\ndata: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"一段内容"}}]}\n\n'
        f"{ending}\n\n"
    )
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=wire))
    async with httpx.AsyncClient(transport=transport) as upstream:
        provider = OpenAICompatibleProvider(
            base_url="https://example.test/v1",
            api_key="",
            default_model="test",
            http_client=upstream,
        )
        monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: provider)
        response = await client.post(thread, json={"content": "讲讲缓存"})

    delta, terminal = _events(response)
    assert delta == ("delta", {"content": "一段内容"})
    assert "internal detail" not in response.text
    history = [("user", "讲讲缓存")]
    if complete:
        assert terminal[0] == "done"
        history.append(("assistant", "一段内容"))
    else:
        assert terminal[0] == "error" and terminal[1]["code"] == 50001
    assert await _history(client, thread) == history


async def test_committed_response_needs_no_post_commit_read(
    client, db_session, thread, monkeypatch
):
    refresh = db_session.refresh

    async def reject_reply_refresh(instance, **kwargs):
        if isinstance(instance, ChatMessage) and instance.role == "assistant":
            raise TimeoutError("response already committed")
        await refresh(instance, **kwargs)

    monkeypatch.setattr(db_session, "refresh", reject_reply_refresh)
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: MockLLMProvider(["收到"]))
    response = await client.post(thread, json={"content": "准备好了吗"})
    event, data = _events(response)[-1]
    assert event == "done"
    items = (await client.get(thread)).json()["data"]["items"]
    assert len(items) == 2 and items[-1]["id"] == data["message_id"]


async def test_missing_reference_and_invalid_content_leave_thread_untouched(client, thread):
    missing = await client.post(
        thread, json={"content": "总结资料", "referenced_doc_ids": [str(uuid4())]}
    )
    assert (missing.status_code, missing.json()["code"]) == (404, 40401)
    blank = await client.post(thread, json={"content": "  "})
    assert (blank.status_code, blank.json()["code"]) == (400, 40001)
    assert await _history(client, thread) == []
