"""ASGI-level timing, safe labels, and interruption behavior."""

import asyncio
import json
import logging

import pytest
from httpx import ASGITransport, AsyncClient

from app.core import http_metrics
from app.core.http_metrics import HttpMetricsMiddleware, current_request_id
from app.main import ObservedAPI, app, handle_unexpected_error


@pytest.fixture
def events(caplog):
    caplog.set_level(logging.INFO, logger=http_metrics.logger.name)

    def captured():
        records = [record for record in caplog.records if hasattr(record, "http")]
        for record in records:
            assert json.loads(record.getMessage()) == record.http
            assert "private" not in record.getMessage()
        return [record.http for record in records]

    return captured


async def test_routes_never_log_raw_ids_queries_headers_or_unknown_paths(events):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Request-ID": "private-client", "Cookie": "private-cookie"},
    ) as client:
        responses = await asyncio.gather(
            client.get("/api/v1/health?text=private-query"),
            client.get("/api/v1/resumes/private-id"),
            client.request("PRIVATE", "/private-path"),
        )
    records = {entry["request_id"]: entry for entry in events()}
    assert len(records) == 3
    expected = [
        ("GET", "/api/v1/health"),
        ("GET", "/api/v1/resumes/{resume_id}"),
        ("OTHER", "unmatched"),
    ]
    for response, (method, route) in zip(responses, expected, strict=True):
        rid = response.headers["X-Request-ID"]
        assert rid == response.json()["request_id"] and rid.startswith("req_")
        entry = records[rid]
        assert (entry["method"], entry["route"], entry["status"]) == (
            method,
            route,
            response.status_code,
        )
        assert entry["outcome"] == "completed"
    assert current_request_id() is None


async def test_timings_distinguish_empty_stream_chunks_and_background_work(events, monkeypatch):
    now = 1.0
    monkeypatch.setattr(http_metrics, "perf_counter", lambda: now)
    sent = []

    async def send(message):
        sent.append(message)

    async def stream(scope, receive, emit):
        nonlocal now
        assert scope["state"]["request_id"] == current_request_id()
        now = 1.01
        await emit({"type": "http.response.start", "status": 200})
        now = 1.02
        await emit({"type": "http.response.body", "body": b"", "more_body": True})
        now = 1.03
        await emit({"type": "http.response.body", "body": b"private", "more_body": True})
        assert sent[-1]["body"] == b"private"
        now = 1.07
        await emit({"type": "http.response.body"})
        now = 1.25

    await HttpMetricsMiddleware(stream)({"type": "http", "method": "POST"}, None, send)
    (entry,) = events()
    assert entry["headers_ms"] == 10
    assert entry["first_body_ms"] == 30
    assert entry["duration_ms"] == 70
    assert entry["app_ms"] == 250
    assert current_request_id() is None


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (RuntimeError, "error"),
        (asyncio.CancelledError, "cancelled"),
        (BrokenPipeError, "disconnected"),
        (None, "incomplete"),
    ],
)
async def test_partial_stream_does_not_synthesize_success_or_log_content(events, failure, expected):
    sent = []

    async def send(message):
        if message["type"] == "http.response.body" and failure is BrokenPipeError:
            raise BrokenPipeError("private")
        sent.append(message)

    async def stream(scope, receive, emit):
        await emit({"type": "http.response.start", "status": 200})
        await emit({"type": "http.response.body", "body": b"private", "more_body": True})
        if failure:
            raise failure("private")

    request = HttpMetricsMiddleware(stream)({"type": "http", "method": "GET"}, None, send)
    if failure:
        with pytest.raises(failure):
            await request
    else:
        await request
    (entry,) = events()
    assert entry["status"] == 200 and entry["outcome"] == expected
    assert (entry["first_body_ms"] is None) == (failure is BrokenPipeError)
    assert all(m["type"] == "http.response.start" or m["more_body"] for m in sent)
    assert current_request_id() is None


async def test_client_disconnect_before_headers(events):
    async def receive():
        return {"type": "http.disconnect"}

    async def disconnected(scope, read, send):
        assert await read() == {"type": "http.disconnect"}

    await HttpMetricsMiddleware(disconnected)({"type": "http", "method": "GET"}, receive, None)
    (entry,) = events()
    assert entry["status"] is entry["first_body_ms"] is entry["headers_ms"] is None
    assert entry["outcome"] == "disconnected"


async def test_unexpected_error_is_correlated_with_the_actual_500_response(events):
    failed_app = ObservedAPI(exception_handlers={Exception: handle_unexpected_error})

    @failed_app.get("/fail")
    async def fail():
        raise RuntimeError("private upstream payload")

    async with AsyncClient(
        transport=ASGITransport(app=failed_app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.get("/fail")
    (entry,) = events()
    assert entry["event"] == "http.request"
    assert entry["outcome"] == "error" and entry["status"] == response.status_code == 500
    assert entry["request_id"] == response.headers["X-Request-ID"] == response.json()["request_id"]
    assert entry["headers_ms"] <= entry["first_body_ms"] <= entry["duration_ms"] <= entry["app_ms"]
    assert current_request_id() is None


async def test_concurrent_requests_do_not_share_correlation_ids(events):
    barrier = asyncio.Barrier(2)

    async def handler(scope, receive, send):
        rid = scope["state"]["request_id"]
        await barrier.wait()
        assert current_request_id() == rid
        await send({"type": "http.response.start", "status": 204})
        await send({"type": "http.response.body"})

    async def discard(message):
        pass

    observed = HttpMetricsMiddleware(handler)
    await asyncio.gather(*(observed({"type": "http"}, None, discard) for _ in range(2)))
    rows = events()
    assert len({row["request_id"] for row in rows}) == 2
    assert all(row["first_body_ms"] is None for row in rows)
    assert current_request_id() is None
