import asyncio
import json
import math
import wave
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.providers.embedding import (
    MockEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
    create_embedding_provider,
)
from app.providers.llm import (
    MODEL_CAPACITY,
    MockLLMProvider,
    OpenAICompatibleProvider,
    StructuredOutputError,
    create_llm_provider,
)
from app.providers.speech import MockSpeechProvider, TranscriptSegment, create_speech_provider
from app.providers.storage import (
    LocalStorageProvider,
    S3StorageProvider,
    create_storage_provider,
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
    provider = MockLLMProvider(responses=["not json", '{"answer":"ready","score":7}'])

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
        chunks = [chunk async for chunk in provider.stream([{"role": "user", "content": "hello"}])]

    assert chunks == ["hello ", "world"]


@pytest.mark.asyncio
async def test_mock_speech_provider_returns_deterministic_chinese_segments() -> None:
    provider = create_speech_provider(Settings(speech_provider="mock", _env_file=None))

    assert isinstance(provider, MockSpeechProvider)
    segments = await provider.transcribe(b"mock audio", filename="interview.wav")

    assert segments == [
        TranscriptSegment(
            start_seconds=0.0,
            end_seconds=2.4,
            speaker="interviewer",
            text="请先介绍一下你在这个项目中的主要工作。",
        ),
        TranscriptSegment(
            start_seconds=2.4,
            end_seconds=5.1,
            speaker="candidate",
            text="我负责核心接口设计和性能优化。",
        ),
    ]


@pytest.mark.asyncio
async def test_mock_speech_synthesis_returns_repeatable_wav_bytes() -> None:
    provider = MockSpeechProvider()

    first = await provider.synthesize("你好")
    second = await provider.synthesize("你好")

    assert first == second
    with wave.open(BytesIO(first), "rb") as audio:
        assert audio.getnchannels() == 1
        assert audio.getframerate() == 8000
        assert audio.getnframes() == 2 * 800


@pytest.mark.asyncio
async def test_mock_embeddings_are_deterministic_normalized_1024_dimensional() -> None:
    provider = create_embedding_provider(Settings(_env_file=None))

    assert isinstance(provider, MockEmbeddingProvider)
    first = await provider.embed(["Kafka 幂等键", "Redis AOF"])
    second = await provider.embed(["Kafka 幂等键", "Redis AOF"])

    assert first == second
    assert len(first) == 2
    for vector in first:
        assert len(vector) == 1024
        assert math.isclose(sum(value * value for value in vector), 1.0, abs_tol=1e-12)


@pytest.mark.asyncio
async def test_openai_compatible_embedding_provider_sorts_by_input_index() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert str(request.url) == "https://example.test/v1/embeddings"
        assert payload == {
            "model": "embed-model",
            "input": ["first", "second"],
            "dimensions": 2,
        }
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0]},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleEmbeddingProvider(
            base_url="https://example.test/v1",
            api_key="test-key",
            model="embed-model",
            dimensions=2,
            http_client=client,
        )
        vectors = await provider.embed(["first", "second"])

    assert vectors == [[1.0, 0.0], [0.0, 1.0]]


@pytest.mark.asyncio
async def test_local_storage_round_trip_and_traversal_rejection(tmp_path: Path) -> None:
    provider = LocalStorageProvider(tmp_path / "uploads")

    key = await provider.put("users/demo/resume.pdf", b"pdf-bytes", "application/pdf")

    assert key == "users/demo/resume.pdf"
    assert await provider.get(key) == b"pdf-bytes"
    await provider.delete(key)
    with pytest.raises(FileNotFoundError):
        await provider.get(key)
    for traversal_key in ("../outside.txt", "..\\outside.txt", "/outside.txt"):
        with pytest.raises(ValueError, match="safe relative storage key"):
            await provider.put(traversal_key, b"blocked")


@pytest.mark.asyncio
async def test_s3_storage_put_get_delete_uses_bucket_object_calls() -> None:
    class FakeBody:
        def __init__(self) -> None:
            self.closed = False

        def read(self) -> bytes:
            return b"s3-object"

        def close(self) -> None:
            self.closed = True

    class FakeS3Client:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []
            self.body = FakeBody()

        def put_object(self, **kwargs: object) -> None:
            self.calls.append(("put_object", kwargs))

        def get_object(self, **kwargs: object) -> dict[str, FakeBody]:
            self.calls.append(("get_object", kwargs))
            return {"Body": self.body}

        def delete_object(self, **kwargs: object) -> None:
            self.calls.append(("delete_object", kwargs))

    client = FakeS3Client()
    provider = S3StorageProvider(bucket="lockoffer-test", client=client)

    key = await provider.put("users/demo/voice.wav", b"s3-object", "audio/wav")
    content = await provider.get(key)
    await provider.delete(key)

    assert content == b"s3-object"
    assert client.body.closed
    assert [name for name, _ in client.calls] == ["put_object", "get_object", "delete_object"]
    assert client.calls[0][1] == {
        "Bucket": "lockoffer-test",
        "Key": "users/demo/voice.wav",
        "Body": b"s3-object",
        "ContentType": "audio/wav",
    }


def test_storage_factory_selects_local_provider(tmp_path: Path) -> None:
    settings = Settings(storage_provider="local", local_storage_dir=tmp_path, _env_file=None)

    assert isinstance(create_storage_provider(settings), LocalStorageProvider)


def _chat_answer(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.mark.asyncio
async def test_corrections_share_one_wall_clock_budget():
    attempts = 0

    async def slow(request):
        nonlocal attempts
        attempts += 1
        await asyncio.sleep(0.08)
        return _chat_answer("invalid" if attempts == 1 else '{"answer":"ok","score":1}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as client:
        llm = OpenAICompatibleProvider(
            base_url="https://example.test",
            api_key="",
            default_model="fake",
            http_client=client,
            timeout=0.13,
        )
        with pytest.raises(TimeoutError):
            await llm.complete_structured([], response_model=Answer)
    assert attempts == 2


@pytest.mark.asyncio
async def test_model_capacity_shared_across_clients_and_released_on_cancellation():
    capacity = MODEL_CAPACITY.size
    entered = asyncio.Event()
    resume = asyncio.Event()
    attempts = 0

    async def block(request):
        nonlocal attempts
        attempts += 1
        if attempts == capacity:
            entered.set()
        await resume.wait()
        return _chat_answer("ok")

    async with httpx.AsyncClient(transport=httpx.MockTransport(block)) as client:

        def provider(timeout=3):
            return OpenAICompatibleProvider(
                base_url="https://example.test",
                api_key="",
                default_model="fake",
                http_client=client,
                timeout=timeout,
            )

        active = [asyncio.create_task(provider().complete([])) for _ in range(capacity)]
        try:
            await asyncio.wait_for(entered.wait(), 2)
            async with asyncio.timeout(1):
                with pytest.raises(TimeoutError):
                    await anext(provider(0.04).stream([]))
            assert attempts == capacity
            active[0].cancel()
            with pytest.raises(asyncio.CancelledError):
                await active[0]
            extra = asyncio.create_task(provider().complete([]))
            active.append(extra)
            async with asyncio.timeout(1):
                while attempts != capacity + 1:
                    await asyncio.sleep(0.001)
        finally:
            resume.set()
            await asyncio.gather(*active, return_exceptions=True)
        assert extra.result() == "ok"
