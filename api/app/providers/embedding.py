from __future__ import annotations

import hashlib
import math
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Literal, Protocol

import httpx

from app.core.config import Settings, get_settings


class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class MockEmbeddingProvider:
    """Hash-based deterministic embeddings for offline runs and repeatable tests."""

    def __init__(self, dimensions: int = 1024) -> None:
        if dimensions < 1:
            raise ValueError("embedding dimensions must be positive")
        self.dimensions = dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        source = b"lockoffer-mock-embedding-v1\0" + text.encode("utf-8")
        values: list[float] = []
        counter = 0
        while len(values) < self.dimensions:
            digest = hashlib.sha256(source + counter.to_bytes(4, "big")).digest()
            for offset in range(0, len(digest), 4):
                integer = int.from_bytes(digest[offset : offset + 4], "big")
                values.append((integer / 0xFFFFFFFF) * 2.0 - 1.0)
                if len(values) == self.dimensions:
                    break
            counter += 1
        norm = math.sqrt(math.fsum(value * value for value in values))
        return [value / norm for value in values]


class OpenAICompatibleEmbeddingProvider:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        dimensions: int = 1024,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
    ) -> None:
        if dimensions < 1:
            raise ValueError("embedding dimensions must be positive")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._dimensions = dimensions
        self._http_client = http_client
        self._timeout = timeout

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._client() as client:
            response = await client.post(
                f"{self._base_url}/embeddings",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"model": self._model, "input": list(texts), "dimensions": self._dimensions},
            )
        response.raise_for_status()
        data = response.json().get("data")
        if not isinstance(data, list) or len(data) != len(texts):
            raise ValueError("embedding response count does not match input count")
        indexed: dict[int, list[float]] = {}
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("index"), int):
                raise ValueError("embedding response item is missing its index")
            vector = item.get("embedding")
            if not isinstance(vector, list) or len(vector) != self._dimensions:
                raise ValueError(
                    f"embedding response must contain {self._dimensions}-dimensional vectors"
                )
            if item["index"] in indexed or not 0 <= item["index"] < len(texts):
                raise ValueError("embedding response contains an invalid index")
            if any(not isinstance(value, (int, float)) for value in vector):
                raise ValueError("embedding vector values must be numeric")
            indexed[item["index"]] = [float(value) for value in vector]
        if len(indexed) != len(texts):
            raise ValueError("embedding response indices are incomplete")
        return [indexed[index] for index in range(len(texts))]


def create_embedding_provider(
    settings: Settings | None = None,
    *,
    provider: Literal["mock", "openai_compatible"] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> EmbeddingProvider:
    settings = settings or get_settings()
    api_key = settings.embedding_api_key.get_secret_value()
    selected = provider or ("openai_compatible" if api_key else "mock")
    if selected == "mock":
        return MockEmbeddingProvider(settings.embedding_dim)
    if not api_key:
        raise ValueError("EMBEDDING_API_KEY is required for openai_compatible embeddings")
    return OpenAICompatibleEmbeddingProvider(
        base_url=settings.embedding_base_url,
        api_key=api_key,
        model=settings.embedding_model,
        dimensions=settings.embedding_dim,
        http_client=http_client,
    )
