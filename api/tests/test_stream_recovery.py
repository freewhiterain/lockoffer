"""Exercise consecutive requests on one chat thread and one simulated upstream."""

import json

import httpx
import pytest

from app.api.v1.chat import get_chat_llm
from app.main import app
from app.providers.llm import OpenAICompatibleProvider


class _InterruptedBody(httpx.AsyncByteStream):
    def __init__(self, fault):
        self.fault = fault
        self.closed = False

    async def __aiter__(self):
        if self.fault == "rate-limit":
            yield b'{"error":{"message":"private quota detail"}}'
            return
        if self.fault == "first-byte-timeout":
            raise httpx.ReadTimeout("private timeout detail")
        yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
        if self.fault == "midstream-timeout":
            raise httpx.ReadTimeout("private timeout detail")
        yield b'data: {"choices":[{"delta":{"content":"unfinished'

    async def aclose(self):
        self.closed = True


def _events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for event, data in (frame.splitlines() for frame in response.text.strip().split("\n\n"))
    ]


async def _messages(client, path):
    response = await client.get(path)
    assert response.status_code == 200
    return response.json()["data"]["items"]


@pytest.mark.parametrize(
    "fault", ["rate-limit", "first-byte-timeout", "midstream-timeout", "truncated-json"]
)
async def test_next_turn_recovers_with_clean_history_and_same_provider(
    client, api_user, monkeypatch, fault
):
    thread = await client.post("/api/v1/chat/threads", json={})
    assert thread.status_code == 201
    path = f"/api/v1/chat/threads/{thread.json()['data']['thread']['id']}/messages"
    interrupted = _InterruptedBody(fault)
    calls = []

    def upstream(request):
        calls.append(json.loads(request.content)["messages"])
        if len(calls) == 1:
            return httpx.Response(429 if fault == "rate-limit" else 200, stream=interrupted)
        return httpx.Response(
            200, content='data: {"choices":[{"delta":{"content":"完整回答"}}]}\n\ndata: [DONE]\n\n'
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        provider = OpenAICompatibleProvider(
            base_url="https://example.test/v1", api_key="", default_model="test", http_client=http
        )
        monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: provider)
        failed = await client.post(path, json={"content": "介绍索引"})
        events = _events(failed)
        assert len(calls) == 1 and interrupted.closed
        assert "private" not in failed.text and "unfinished" not in failed.text
        assert events[-1][0] == "error" and events[-1][1]["code"] == 50001
        if fault in {"midstream-timeout", "truncated-json"}:
            assert events[:-1] == [("delta", {"content": "partial"})]
        else:
            assert len(events) == 1
        saved = await _messages(client, path)
        assert [(m["role"], m["content"]) for m in saved] == [("user", "介绍索引")]

        retry = await client.post(path, json={"content": "请继续"})
        delta, done = _events(retry)
        assert delta == ("delta", {"content": "完整回答"})
        assert done[0] == "done"

    assert len(calls) == 2
    history = [m for m in calls[-1] if m["role"] != "system"]
    assert [m["role"] for m in history] == ["user", "user"]
    assert "介绍索引" in history[0]["content"] and "请继续" in history[1]["content"]
    assert all("partial" not in m["content"] for m in calls[-1])
    result = await _messages(client, path)
    assert [(m["role"], m["content"]) for m in result] == [
        ("user", "介绍索引"),
        ("user", "请继续"),
        ("assistant", "完整回答"),
    ]
    assert result[-1]["id"] == done[1]["message_id"]
