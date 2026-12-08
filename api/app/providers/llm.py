from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings

ChatMessage = dict[str, str]
ModelT = TypeVar("ModelT", bound=BaseModel)


class StructuredOutputError(ValueError):
    """The provider did not produce output that matched the requested Pydantic model."""


class LLMProvider(Protocol):
    async def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> str: ...

    async def complete_structured(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        response_model: type[ModelT],
        model: str | None = None,
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> ModelT: ...

    def stream(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]: ...


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    fence_match = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    if cleaned and not cleaned.startswith(("{", "[")):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return cleaned


class _StructuredOutputMixin:
    async def complete_structured(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        response_model: type[ModelT],
        model: str | None = None,
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> ModelT:
        schema = json.dumps(response_model.model_json_schema(), ensure_ascii=False, indent=2)
        system_message = {
            "role": "system",
            "content": (
                "Return only a valid JSON object matching the requested Pydantic model. "
                "Do not include Markdown fences. JSON schema:\n" + schema
            ),
        }
        request_messages = [dict(message) for message in messages]
        if request_messages and request_messages[0].get("role") == "system":
            request_messages[0]["content"] += "\n\n" + system_message["content"]
        else:
            request_messages.insert(0, system_message)

        retries = min(max(max_retries, 0), 2)
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            response = await self._complete_response(
                request_messages,
                model=model,
                temperature=temperature,
                structured=True,
            )
            try:
                payload = json.loads(_strip_json_fences(response))
                return response_model.model_validate(payload)
            except (json.JSONDecodeError, ValidationError, TypeError) as error:
                last_error = error
                if attempt >= retries:
                    break
                request_messages = [
                    *request_messages,
                    {"role": "assistant", "content": response},
                    {
                        "role": "user",
                        "content": (
                            "Please correct your previous response. It must be a JSON object "
                            f"valid for the requested schema. Validation error: {error}"
                        ),
                    },
                ]

        raise StructuredOutputError(
            f"Could not produce valid {response_model.__name__} after {retries} correction retries"
        ) from last_error

    async def _complete_response(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None,
        temperature: float,
        structured: bool,
    ) -> str:
        return await self.complete(messages, model=model, temperature=temperature)  # type: ignore[attr-defined]


class MockLLMProvider(_StructuredOutputMixin):
    """Deterministic provider for local development, tests, and seed operations."""

    def __init__(self, responses: Sequence[str] = ()) -> None:
        self._responses = deque(responses)
        self.requests: list[list[ChatMessage]] = []

    async def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> str:
        self.requests.append([dict(message) for message in messages])
        return self._responses.popleft() if self._responses else "Mock response."

    async def _complete_response(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None,
        temperature: float,
        structured: bool,
    ) -> str:
        return await self.complete(messages, model=model, temperature=temperature)

    async def stream(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        response = await self.complete(messages, model=model, temperature=temperature)
        for start in range(0, len(response), 8):
            yield response[start : start + 8]


class OpenAICompatibleProvider(_StructuredOutputMixin):
    """Async chat-completions client for OpenAI-compatible provider endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        default_model: str,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 90.0,
        reasoning_effort: str | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._default_model = default_model
        self._http_client = http_client
        self._timeout = timeout
        self._reasoning_effort = reasoning_effort

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _payload(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None,
        temperature: float,
        stream: bool = False,
        structured: bool = False,
    ) -> dict[str, Any]:
        selected_model = model or self._default_model
        payload: dict[str, Any] = {
            "model": selected_model,
            "messages": [dict(message) for message in messages],
            "temperature": temperature,
        }
        if stream:
            payload["stream"] = True
        if structured:
            payload["response_format"] = {"type": "json_object"}
        effort = self._reasoning_effort
        if effort is None and "deepseek-flash" in selected_model.lower():
            effort = "low"
        if effort in {"low", "high", "max"}:
            payload["reasoning_effort"] = effort
        return payload

    async def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> str:
        payload = self._payload(messages, model=model, temperature=temperature)
        async with self._client() as client:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
        response.raise_for_status()
        return self._extract_content(response.json())

    async def _complete_response(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None,
        temperature: float,
        structured: bool,
    ) -> str:
        if not structured:
            return await self.complete(messages, model=model, temperature=temperature)
        payload = self._payload(
            messages, model=model, temperature=temperature, structured=True
        )
        async with self._client() as client:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
        response.raise_for_status()
        return self._extract_content(response.json())

    @staticmethod
    def _extract_content(payload: Mapping[str, Any]) -> str:
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("OpenAI-compatible response is missing message content") from error
        if not isinstance(content, str):
            raise ValueError("OpenAI-compatible message content must be a string")
        return content

    async def stream(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        payload = self._payload(
            messages, model=model, temperature=temperature, stream=True
        )
        async with self._client() as client:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        yield content


def create_llm_provider(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> LLMProvider:
    settings = settings or get_settings()
    if settings.llm_provider == "mock":
        return MockLLMProvider()
    api_key = settings.llm_api_key.get_secret_value()
    if not api_key:
        raise ValueError("LLM_API_KEY is required when LLM_PROVIDER=openai_compatible")
    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=api_key,
        default_model=settings.llm_model_fast,
        http_client=http_client,
    )
