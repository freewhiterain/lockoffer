from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from typing import Literal, Protocol

import httpx

from app.core.config import Settings, get_settings


class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def _lexical_features(text: str) -> Iterator[str]:
    """Keep feature order stable so hash collisions accumulate in the same order."""
    lowered = text.strip().lower()
    words = re.findall(r"[a-z0-9_+#.-]{2,}", lowered)
    for word in words:
        yield f"w:{word}"
    for word in words:
        if len(word) >= 4:
            for idx in range(len(word) - 2):
                yield f"c3:{word[idx : idx + 3]}"
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(run) == 1:
            yield f"z1:{run}"
            continue
        for idx in range(len(run) - 1):
            yield f"z2:{run[idx : idx + 2]}"
        for idx in range(len(run) - 2):
            yield f"z3:{run[idx : idx + 3]}"


class MockEmbeddingProvider:
    """Hash-based deterministic embeddings for offline runs and repeatable tests."""

    def __init__(self, dimensions: int = 1024) -> None:
        if dimensions < 1:
            raise ValueError("embedding dimensions must be positive")
        self.dimensions = dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def _fallback_vector(self, text: str) -> list[float]:
        """Use the original bytes for inputs without indexable words or CJK characters."""
        source = b"lockoffer-mock-embedding-v2\0" + text.encode("utf-8")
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

    def _vector(self, text: str) -> list[float]:
        """Deterministic signed feature-hashing over CJK n-grams and ASCII words.

        Produces unit-L2 normalized vectors with genuine lexical/semantic cosine
        overlap for offline runs while remaining 100% repeatable in tests.
        """
        counts = Counter(_lexical_features(text))
        if not counts:
            return self._fallback_vector(text)

        values = [0.0] * self.dimensions
        for feat, count in counts.items():
            weight = 1.0 + math.log1p(count)
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=12).digest()
            idx1 = int.from_bytes(digest[0:4], "big") % self.dimensions
            sign1 = 1.0 if (digest[4] & 1) else -1.0
            idx2 = int.from_bytes(digest[5:9], "big") % self.dimensions
            sign2 = 1.0 if (digest[9] & 1) else -1.0
            values[idx1] += sign1 * weight
            values[idx2] += sign2 * (0.5 * weight)

        norm = math.sqrt(math.fsum(value * value for value in values))
        if norm <= 1e-12:
            values[0] = 1.0
            return values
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
    settings = settings.for_actor() if settings is not None else get_settings()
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
