from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from copy import copy
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from app import trial_transport
from app.core.capacity import Capacity
from app.core.config import Settings, get_settings
from app.models import User
from app.providers.model_metrics import ModelAttempt, measure_attempt

ChatMessage = dict[str, str]
ModelT = TypeVar("ModelT", bound=BaseModel)
# Leave time for the database write before a 30-second evaluation lease expires.
GRADING_TIMEOUT_SECONDS = 22.0
MODEL_CAPACITY = Capacity(16)
_DEEPSEEK_ENDPOINTS = {"https://api.deepseek.com", "https://api.deepseek.com/v1"}


async def _omit_cookies(request: httpx.Request) -> None:
    # Authorization is set per request. Never carry upstream session state to another turn.
    request.headers.pop("Cookie", None)


@asynccontextmanager
async def live_grading_client(settings: Settings) -> AsyncIterator[httpx.AsyncClient | None]:
    """A bounded, worker-local pool for the built-in live model only."""
    if (
        settings.llm_provider != "openai_compatible"
        or settings.llm_base_url.rstrip("/") not in _DEEPSEEK_ENDPOINTS
        or settings.llm_model_fast != "deepseek-flash"
    ):
        yield None
        return
    async with httpx.AsyncClient(
        limits=httpx.Limits(max_connections=32, max_keepalive_connections=8, keepalive_expiry=60),
        timeout=httpx.Timeout(GRADING_TIMEOUT_SECONDS, connect=8.0, pool=5.0),
        event_hooks={"request": [_omit_cookies]},
    ) as client:
        yield client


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
    _timeout: float = 90.0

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
        deadline = asyncio.get_running_loop().time() + self._timeout
        for attempt in range(retries + 1):
            # Backpressure and all schema corrections share the initial deadline.
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError("Structured output deadline exceeded")
            async with asyncio.timeout_at(deadline):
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


class _StreamDelta(BaseModel):
    content: str | None = None


class _StreamChoice(BaseModel):
    delta: _StreamDelta | None = None
    # This client only requests text. A length cutoff or refusal is incomplete.
    finish_reason: Literal["stop"] | None = None


class _StreamChunk(BaseModel):
    choices: list[_StreamChoice]
    usage: Any = None
    error: None = None


async def _stream_text(lines: AsyncIterator[str], attempt: ModelAttempt) -> AsyncIterator[str]:
    stopped = False
    async for line in lines:
        if not line.startswith("data:"):
            continue
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            return
        chunk = _StreamChunk.model_validate_json(data)
        attempt.observe_usage(chunk.usage)
        if not chunk.choices:  # Usage-only frame
            continue
        choice = chunk.choices[0]
        if choice.delta and choice.delta.content:
            if stopped:
                raise ValueError("Unexpected text after end of completion")
            if attempt.first_text_ms is None:
                attempt.first_text_ms = attempt.elapsed()
            yield choice.delta.content
        stopped |= choice.finish_reason == "stop"
    # Some gateways close immediately after a final stop frame.
    if not stopped:
        raise ValueError("Incomplete chat completion stream")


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
        sponsored: bool = False,
    ) -> None:
        self._sponsored = sponsored
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._default_model = default_model
        self._http_client = http_client
        self._timeout = timeout
        self._reasoning_effort = reasoning_effort
        self._interactive = False

    def for_live_turn(self, pool: httpx.AsyncClient | None = None) -> OpenAICompatibleProvider:
        """Scope the latency preference to one request, even if the client is shared."""
        client = copy(self)
        client._interactive = True
        if self._http_client is None and self._base_url in _DEEPSEEK_ENDPOINTS:
            client._http_client = pool
        return client

    def for_verification(self) -> OpenAICompatibleProvider:
        """Use the configured reasoning level on this call, keeping the pooled client."""
        client = copy(self)
        client._interactive = False
        return client

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._sponsored:
            async with httpx.AsyncClient(
                transport=trial_transport.TrialTransport(), timeout=self._timeout, trust_env=False
            ) as client:
                yield client
            return
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            yield client

    def _headers(self) -> dict[str, str]:
        if not self._api_key.strip():
            return {}
        return {"Authorization": f"Bearer {self._api_key}"}

    def uses_live_flash(self, model: str) -> bool:
        """Only the built-in voice grader opts into the low-latency profile."""
        return (
            self._interactive
            and self._reasoning_effort is None
            and model == "deepseek-flash"
            and self._base_url in _DEEPSEEK_ENDPOINTS
        )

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
            if self._base_url in _DEEPSEEK_ENDPOINTS:
                payload["stream_options"] = {"include_usage": True}
        if structured:
            payload["response_format"] = {"type": "json_object"}
        effort = self._reasoning_effort
        if structured and self.uses_live_flash(selected_model):
            payload["thinking"] = {"type": "disabled"}
            return payload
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
        async with asyncio.timeout(self._timeout):
            return await self._request_content(payload, "complete")

    def _metric_model(self, payload: dict[str, Any]) -> str:
        # A custom deployment name may contain identifying information.
        if self._base_url in _DEEPSEEK_ENDPOINTS:
            if payload["model"] in (
                "deepseek-flash",
                "deepseek-pro",
                "deepseek-chat",
                "deepseek-reasoner",
            ):
                return payload["model"]
            return "deepseek"
        return "other"

    async def _request_content(self, payload: dict[str, Any], operation: str) -> str:
        with measure_attempt(operation, self._metric_model(payload)) as attempt:
            async with MODEL_CAPACITY.slot(wait=self._timeout), self._client() as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
            attempt.status = response.status_code
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict):
                attempt.observe_usage(data.get("usage"))
            return self._extract_content(data)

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
        payload = self._payload(messages, model=model, temperature=temperature, structured=True)
        return await self._request_content(payload, "structured")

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
        payload = self._payload(messages, model=model, temperature=temperature, stream=True)
        with measure_attempt("stream", self._metric_model(payload)) as attempt:
            async with MODEL_CAPACITY.slot(wait=self._timeout), self._client() as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    attempt.status = response.status_code
                    response.raise_for_status()
                    async for text in _stream_text(response.aiter_lines(), attempt):
                        yield text


def create_llm_provider(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> LLMProvider:
    settings = settings.for_actor() if settings is not None else get_settings()
    if settings.llm_provider == "mock":
        return MockLLMProvider()
    api_key = settings.llm_api_key.get_secret_value()
    if not api_key:
        raise ValueError("LLM_API_KEY is required when LLM_PROVIDER=openai_compatible")
    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=api_key,
        default_model=settings.llm_model_fast,
        sponsored=api_key == trial_transport.MARKER,
        http_client=http_client,
    )


@dataclass(frozen=True)
class ResolvedLLM:
    provider: LLMProvider
    model_fast: str
    model_strong: str
    profile_id: str
    profile_name: str
    provider_kind: str
    base_url_host: str


class ProfiledLLMProvider:
    """Map default fast calls to the user profile. Strong calls bind their tier explicitly."""

    def __init__(self, resolved: ResolvedLLM, settings: Settings) -> None:
        self._resolved = resolved
        self._settings = settings

    def _model(self, model: str | None) -> str | None:
        if model == self._settings.llm_model_fast:
            return self._resolved.model_fast
        return model

    def strong_target(self) -> tuple[LLMProvider, str]:
        return self._resolved.provider, self._resolved.model_strong

    async def complete(self, messages, *, model=None, temperature=0.2) -> str:
        return await self._resolved.provider.complete(
            messages, model=self._model(model), temperature=temperature
        )

    async def complete_structured(
        self, messages, *, response_model, model=None, temperature=0.2, max_retries=2
    ):
        return await self._resolved.provider.complete_structured(
            messages,
            response_model=response_model,
            model=self._model(model),
            temperature=temperature,
            max_retries=max_retries,
        )

    async def stream(self, messages, *, model=None, temperature=0.2):
        async for chunk in self._resolved.provider.stream(
            messages, model=self._model(model), temperature=temperature
        ):
            yield chunk


def strong_target(provider: LLMProvider) -> tuple[LLMProvider, str]:
    """Select the strong tier even if the server uses one model for both tiers."""
    if isinstance(provider, ProfiledLLMProvider):
        # Unwrap once so a custom name matching the server fast model isn't remapped.
        return provider.strong_target()
    return provider, get_settings().llm_model_strong


def resolve_user_llm(
    user: User | None,
    settings: Settings | None = None,
    *,
    profile_id: str | None = None,
) -> ResolvedLLM:
    """Resolve a user's selected profile without changing the legacy factory behavior."""
    settings = settings.for_actor() if settings is not None else get_settings()
    preferences = user.preferences if user and isinstance(user.preferences, dict) else {}
    config = preferences.get("_llm_config", {})
    config = config if isinstance(config, dict) else {}
    profiles = config.get("profiles", [])
    profiles = profiles if isinstance(profiles, list) else []
    selected_id = profile_id or config.get("active_profile_id", "default")
    if selected_id != "default":
        profile = next(
            (item for item in profiles if isinstance(item, dict) and item.get("id") == selected_id),
            None,
        )
        if profile is not None:
            base_url = str(profile.get("base_url", "")).rstrip("/")
            parsed = urlparse(base_url)
            model_fast = str(profile.get("model_fast", "")).strip()
            model_strong = str(profile.get("model_strong") or model_fast).strip()
            provider = OpenAICompatibleProvider(
                base_url=base_url,
                api_key=str(profile.get("api_key", "") or ""),
                default_model=model_fast,
                reasoning_effort=profile.get("reasoning_effort"),
            )
            return ResolvedLLM(
                provider=provider,
                model_fast=model_fast,
                model_strong=model_strong,
                profile_id=str(profile.get("id")),
                profile_name=str(profile.get("name", "自定义模型")),
                provider_kind="openai_compatible",
                base_url_host=parsed.hostname or "",
            )

    provider = create_llm_provider(settings)
    parsed = urlparse(settings.llm_base_url)
    return ResolvedLLM(
        provider=provider,
        model_fast=settings.llm_model_fast,
        model_strong=settings.llm_model_strong,
        profile_id="default",
        profile_name="系统默认模型",
        provider_kind=settings.llm_provider,
        base_url_host=parsed.hostname or "",
    )
