import json
import logging

import httpx
import pytest
from pydantic import BaseModel

from app.providers.llm import OpenAICompatibleProvider


@pytest.fixture
def attempts(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.lockoffer.model")

    def events():
        rows = [r for r in caplog.records if hasattr(r, "model")]
        assert rows and all("sensitive" not in r.getMessage() for r in rows)
        return [r.model for r in rows]

    return events


def provider(client, endpoint="https://sensitive.example"):
    return OpenAICompatibleProvider(
        base_url=endpoint, api_key="sensitive", default_model="sensitive-model", http_client=client
    )


MESSAGES = [{"role": "user", "content": "sensitive"}]


@pytest.mark.parametrize("official", [True, False])
async def test_stream_tracks_final_usage_without_buffering_or_exposing_inputs(attempts, official):
    def handler(request):
        data = json.loads(request.content)
        if official:
            assert data["stream_options"] == {"include_usage": True}
        else:
            assert "stream_options" not in data
        return httpx.Response(
            200,
            content=(
                b'data: {"choices":[{"delta":{"content":"sensitive"}}]}\n\n'
                b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                b'data: {"choices":[],"usage":{"prompt_tokens":0,"completion_tokens":2,'
                b'"total_tokens":2,"details":"sensitive"}}\n\n'
                b"data: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        llm = provider(client, "https://api.deepseek.com/v1") if official else provider(client)
        assert [v async for v in llm.stream(MESSAGES)] == ["sensitive"]
    (row,) = attempts()
    assert row["outcome"] == "completed" and row["operation"] == "stream"
    assert row["prompt_tokens"] == 0 and row["completion_tokens"] == row["total_tokens"] == 2
    assert 0 <= row["first_text_ms"] <= row["duration_ms"]
    assert row["request_id"] is None


async def test_malformed_usage_cannot_invalidate_content_or_report_fake_counts(attempts):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "sensitive"}}],
                "usage": {
                    "total_tokens": True,
                    "prompt_tokens": "sensitive",
                    "completion_tokens": -8,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await provider(client).complete(MESSAGES) == "sensitive"
    (row,) = attempts()
    assert row["operation"] == "complete" and row["outcome"] == "completed"
    assert row["total_tokens"] is row["prompt_tokens"] is row["completion_tokens"] is None


async def test_each_paid_attempt_is_counted_even_on_format_retry(attempts):
    class Answer(BaseModel):
        score: int

    answers = iter(["sensitive", '{"score":42}'])

    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": next(answers)}}],
                "usage": {"total_tokens": 4},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await provider(client).complete_structured(
            MESSAGES, response_model=Answer, max_retries=1
        )
    assert result.score == 42
    assert [(r["operation"], r["total_tokens"]) for r in attempts()] == [
        ("structured", 4),
        ("structured", 4),
    ]


@pytest.mark.parametrize("outcome", ["timeout", "http_error", "invalid_response", "cancelled"])
async def test_failed_or_interrupted_stream_records_once(attempts, outcome):
    def handler(request):
        if outcome == "timeout":
            raise httpx.ReadTimeout("sensitive")
        if outcome == "http_error":
            return httpx.Response(429, text="sensitive")
        return httpx.Response(
            200, content=b'data: {"choices":[{"delta":{"content":"sensitive"}}]}\n\n'
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        stream = provider(client).stream(MESSAGES)
        if outcome == "cancelled":
            assert await anext(stream) == "sensitive"
            await stream.aclose()
        else:
            with pytest.raises((httpx.HTTPError, ValueError)):
                _ = [x async for x in stream]
    (row,) = attempts()
    assert row["outcome"] == outcome
    assert row["total_tokens"] is None
    if outcome == "http_error":
        assert row["status"] == 429
