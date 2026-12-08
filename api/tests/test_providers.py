import json

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.providers.llm import (
    MockLLMProvider,
    OpenAICompatibleProvider,
    StructuredOutputError,
    create_llm_provider,
)


class Answer(BaseModel):
    answer: str
    score: int


@pytest.mark.asyncio
async def test_factory_selects_mock_provider_from_settings() -> None:
    settings = Settings(llm_provider="mock", _env_file=None)

    provider = create_llm_provider(settings)

    assert isinstance(provider, MockLLMProvider)
    assert await provider.complete([{"role": "user", "content": "hello"}]) == "Mock response."


@pytest.mark.asyncio
async def test_mock_structured_output_retries_validation_once() -> None:
    provider = MockLLMProvider(
        responses=["not json", '{"answer":"ready","score":7}']
    )

    result = await provider.complete_structured(
        [{"role": "user", "content": "produce an answer"}], response_model=Answer
    )

    assert result == Answer(answer="ready", score=7)
    assert len(provider.requests) == 2
    assert "correct" in provider.requests[1][-1]["content"].lower()


@pytest.mark.asyncio
async def test_structured_output_clamps_correction_retries_to_two() -> None:
    provider = MockLLMProvider(responses=["bad"] * 5)

    with pytest.raises(StructuredOutputError):
        await provider.complete_structured(
            [{"role": "user", "content": "produce an answer"}],
            response_model=Answer,
            max_retries=50,
        )

    assert len(provider.requests) == 3


@pytest.mark.asyncio
async def test_openai_compatible_normal_response_uses_chat_completions_api() -> None:
    observed: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        observed["url"] = str(request.url)
        observed["authorization"] = request.headers.get("authorization")
        observed["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "hello from model"}}]},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://example.test/v1",
            api_key="test-key",
            default_model="fast-model",
            http_client=client,
        )
        result = await provider.complete([{"role": "user", "content": "hello"}])

    assert result == "hello from model"
    assert observed["url"] == "https://example.test/v1/chat/completions"
    assert observed["authorization"] == "Bearer test-key"
    assert observed["payload"] == {
        "model": "fast-model",
        "messages": [{"role": "user", "content": "hello"}],
        "temperature": 0.2,
    }


@pytest.mark.asyncio
async def test_openai_compatible_structured_response_enables_json_mode() -> None:
    requests: list[dict[str, object]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        response = '{"answer":"structured","score":9}'
        return httpx.Response(200, json={"choices": [{"message": {"content": response}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://example.test/v1",
            api_key="test-key",
            default_model="fast-model",
            http_client=client,
        )
        result = await provider.complete_structured(
            [{"role": "user", "content": "answer"}], response_model=Answer
        )

    assert result == Answer(answer="structured", score=9)
    assert requests[0]["response_format"] == {"type": "json_object"}
    assert "JSON schema" in requests[0]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_openai_compatible_streams_delta_content() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is True
        return httpx.Response(
            200,
            content=(
                b'data: {"choices":[{"delta":{"content":"hello "}}]}\n\n'
                b'data: {"choices":[{"delta":{"content":"world"}}]}\n\n'
                b"data: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://example.test/v1",
            api_key="test-key",
            default_model="fast-model",
            http_client=client,
        )
        chunks = [
            chunk
            async for chunk in provider.stream([{"role": "user", "content": "hello"}])
        ]

    assert chunks == ["hello ", "world"]

