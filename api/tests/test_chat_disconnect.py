"""Deliver an ASGI disconnect while the chat endpoint is reading the upstream stream."""

import asyncio
import json
import logging

import httpx
import pytest

from app.api.v1.chat import get_chat_llm
from app.core.http_metrics import logger as http_logger
from app.main import app
from app.providers.llm import MockLLMProvider, OpenAICompatibleProvider


class PausedStream(httpx.AsyncByteStream):
    def __init__(self, send_delta):
        self.send_delta = send_delta
        self.reading = asyncio.Event()
        self.cancelled = False
        self.closed = False

    async def __aiter__(self):
        if self.send_delta:
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
        self.reading.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise

    async def aclose(self):
        self.closed = True


async def _disconnect(request, stream):
    # ASGI 2.3 reports a lost client via receive(), even if no more bytes arrive.
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "method": request.method,
        "path": request.url.path,
        "query_string": b"",
        "headers": [(name.lower(), value) for name, value in request.headers.raw],
    }
    sent = []
    delivered = asyncio.Event()
    body_sent = False

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": request.content, "more_body": False}
        await stream.reading.wait()
        if stream.send_delta:
            await delivered.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message.get("body"):
            delivered.set()

    await asyncio.wait_for(app(scope, receive, send), timeout=5)
    assert sent[0]["status"] == 200
    body = b"".join(message.get("body", b"") for message in sent).decode()
    if not stream.send_delta:
        assert not body
    else:
        event, data = body.strip().splitlines()
        assert event == "event: delta"
        assert json.loads(data.removeprefix("data: ")) == {"content": "partial"}


async def _history(client, path):
    response = await client.get(path)
    assert response.status_code == 200
    return [(m["role"], m["content"]) for m in response.json()["data"]["items"]]


@pytest.mark.parametrize("send_delta", [False, True], ids=["before-first-delta", "mid-reply"])
async def test_chat_disconnect_cancels_upstream_and_allows_next_turn(
    client, api_user, monkeypatch, send_delta, caplog
):
    thread = await client.post("/api/v1/chat/threads", json={})
    assert thread.status_code == 201
    path = f"/api/v1/chat/threads/{thread.json()['data']['thread']['id']}/messages"
    stream = PausedStream(send_delta)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    async with httpx.AsyncClient(transport=transport) as upstream:
        llm = OpenAICompatibleProvider(
            base_url="https://example.test/v1",
            api_key="",
            default_model="test",
            http_client=upstream,
        )
        monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=http_logger.name):
            await _disconnect(
                client.build_request("POST", path, json={"content": "介绍索引"}), stream
            )
        (entry,) = [r.http for r in caplog.records if r.name == http_logger.name]
        assert entry["outcome"] == "disconnected" and entry["status"] == 200
        assert (entry["first_body_ms"] is not None) == send_delta
        assert stream.cancelled and stream.closed

    assert await _history(client, path) == [("user", "介绍索引")]
    retry = MockLLMProvider(["完整回复"])
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: retry)
    response = await client.post(path, json={"content": "继续"})
    assert response.status_code == 200 and "event: done" in response.text
    assert await _history(client, path) == [
        ("user", "介绍索引"),
        ("user", "继续"),
        ("assistant", "完整回复"),
    ]
