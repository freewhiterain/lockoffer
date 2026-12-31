from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import APIRouter, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app import trial_voice
from app.api.v1.auth import CurrentUser, Database
from app.core.config import get_settings
from app.core.responses import APIError, success_response
from app.providers.llm import OpenAICompatibleProvider, ResolvedLLM, resolve_user_llm
from app.providers.speech import resolve_user_speech_config

router = APIRouter()
_LLM_CONFIG_KEY = "_llm_config"
_SPEECH_CONFIG_KEY = "_speech_config"
_ASR_PROVIDERS = {"browser", "openai_compatible", "dashscope", "local_sensevoice"}
_TTS_PROVIDERS = {"edge_tts", "browser"}
_CURATED_TTS_VOICES = [
    "zh-CN-YunxiNeural",
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-YunjianNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-YunyangNeural",
]


class SpeechConfigBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qwen_dictation: bool | None = Field(default=None, strict=True)
    qwen_read_aloud: bool | None = Field(default=None, strict=True)
    asr_provider: str | None = None
    asr_base_url: str | None = Field(default=None, max_length=500)
    asr_api_key: str | None = Field(default=None, max_length=2000)
    asr_model: str | None = Field(default=None, max_length=200)
    dashscope_api_key: str | None = Field(default=None, max_length=2000)
    dashscope_model: str | None = Field(default=None, max_length=200)
    local_asr_url: str | None = Field(default=None, max_length=500)
    local_asr_model: str | None = Field(default=None, max_length=200)
    tts_provider: str | None = None
    tts_voice: str | None = Field(default=None, max_length=100)
    tts_rate: str | None = Field(default=None, max_length=20)
    auto_vad: bool | None = None
    vad_silence_ms: int | None = Field(default=None, ge=200, le=10000)
    clear_asr_api_key: bool = False
    clear_dashscope_api_key: bool = False

    @field_validator("asr_provider")
    @classmethod
    def validate_asr_provider(cls, value: str | None) -> str | None:
        if value is not None and value not in _ASR_PROVIDERS:
            raise ValueError("unsupported ASR provider")
        return value

    @field_validator("tts_provider")
    @classmethod
    def validate_tts_provider(cls, value: str | None) -> str | None:
        if value is not None and value not in _TTS_PROVIDERS:
            raise ValueError("unsupported TTS provider")
        return value

    @field_validator("asr_base_url", "local_asr_url")
    @classmethod
    def validate_speech_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            parsed = urlparse(value.strip())
            port = parsed.port
        except ValueError as error:
            raise ValueError("URL must be an absolute HTTP(S) URL") from error
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or (port is not None and not 1 <= port <= 65535)
        ):
            raise ValueError("URL must be an absolute HTTP(S) URL")
        return value.strip().rstrip("/")

    @field_validator("asr_model", "dashscope_model", "local_asr_model", "tts_voice", "tts_rate")
    @classmethod
    def validate_nonblank_speech_text(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("value cannot be blank")
        return value.strip() if value is not None else None

    @field_validator("tts_voice")
    @classmethod
    def validate_voice_id(cls, value: str | None) -> str | None:
        is_safe = value is None or all(
            char.isascii() and (char.isalnum() or char == "-") for char in value
        )
        if not is_safe:
            raise ValueError("invalid voice id")
        return value

    @model_validator(mode="after")
    def validate_clear_flags(self) -> SpeechConfigBody:
        if self.clear_asr_api_key and self.asr_api_key not in (None, ""):
            raise ValueError("clear_asr_api_key cannot be combined with a key")
        if self.clear_dashscope_api_key and self.dashscope_api_key not in (None, ""):
            raise ValueError("clear_dashscope_api_key cannot be combined with a key")
        return self


class ModelProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str | None = None
    model_fast: str = Field(min_length=1, max_length=200)
    model_strong: str | None = Field(default=None, max_length=200)
    reasoning_effort: str | None = Field(default=None, max_length=20)
    set_active: bool = False

    @field_validator("name", "model_fast")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("field cannot be blank")
        return value

    @field_validator("model_strong")
    @classmethod
    def strip_optional_model(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class ModelProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, min_length=1, max_length=500)
    api_key: str | None = None
    model_fast: str | None = Field(default=None, min_length=1, max_length=200)
    model_strong: str | None = Field(default=None, max_length=200)
    reasoning_effort: str | None = Field(default=None, max_length=20)


class ActiveProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1, max_length=80)


class AiPingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None

    @model_validator(mode="after")
    def validate_draft(self) -> AiPingBody:
        if self.profile_id and (self.base_url is not None or self.model is not None):
            raise ValueError("profile_id cannot be combined with draft fields")
        if (self.base_url is None) != (self.model is None):
            raise ValueError("base_url and model must be provided together")
        return self


def _llm_config(user) -> dict[str, Any]:
    preferences = user.preferences if isinstance(user.preferences, dict) else {}
    config = preferences.get(_LLM_CONFIG_KEY)
    if not isinstance(config, dict):
        return {"active_profile_id": "default", "profiles": []}
    profiles = config.get("profiles")
    return {
        "active_profile_id": config.get("active_profile_id", "default"),
        # Copy both levels before editing. Mutating the ORM's original JSON in place
        # hides the change from SQLAlchemy and can leak a rejected partial patch.
        "profiles": [dict(item) for item in profiles] if isinstance(profiles, list) else [],
    }


def _save_llm_config(user, config: dict[str, Any]) -> None:
    preferences = dict(user.preferences) if isinstance(user.preferences, dict) else {}
    preferences[_LLM_CONFIG_KEY] = config
    user.preferences = preferences


def _normalize_base_url(value: str) -> str:
    normalized = value.strip()
    try:
        parsed = urlparse(normalized)
        port = parsed.port
    except ValueError as error:
        raise APIError(400, 40001, "base_url must be a valid HTTP(S) URL") from error
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise APIError(400, 40001, "base_url 必须是有效的 http 或 https 地址")
    normalized = normalized.rstrip("/")
    if normalized.lower().endswith("/chat/completions"):
        normalized = normalized[: -len("/chat/completions")].rstrip("/")
    return normalized


def _masked_key(api_key: str) -> str:
    key = api_key.strip()
    if not key:
        return "未配置"
    suffix = key[-4:]
    return f"sk-****{suffix}" if key.startswith("sk-") else f"****{suffix}"


def _profile_public(profile: dict[str, Any]) -> dict[str, Any]:
    api_key = str(profile.get("api_key", "") or "")
    base_url = str(profile.get("base_url", ""))
    return {
        "id": profile["id"],
        "name": profile["name"],
        "base_url": base_url,
        "base_url_host": urlparse(base_url).hostname or "",
        "model_fast": profile["model_fast"],
        "model_strong": profile["model_strong"],
        "reasoning_effort": profile.get("reasoning_effort"),
        "api_key_masked": _masked_key(api_key),
        "api_key_configured": bool(api_key.strip()),
        "created_at": profile.get("created_at"),
        "updated_at": profile.get("updated_at"),
    }


def _models_data(user, settings=None) -> dict[str, Any]:
    settings = settings or get_settings()
    config = _llm_config(user)
    return {
        "active_profile_id": config["active_profile_id"],
        "default_profile": {
            "id": "default",
            "name": "系统默认模型",
            "is_default": True,
            "llm_provider": settings.llm_provider,
            "base_url_host": urlparse(settings.llm_base_url).hostname or "",
            "model_fast": settings.llm_model_fast,
            "model_strong": settings.llm_model_strong,
            "api_key_configured": bool(settings.llm_api_key.get_secret_value().strip()),
        },
        "profiles": [_profile_public(profile) for profile in config["profiles"]],
    }


def _speech_config_public(user) -> dict[str, Any]:
    config = resolve_user_speech_config(user)
    asr_key = str(config.pop("asr_api_key", "") or "")
    dashscope_key = str(config.pop("dashscope_api_key", "") or "")
    return {
        **config,
        "qwen_available": get_settings().qwen_available(user.id),
        "asr_api_key_masked": _masked_key(asr_key),
        "asr_api_key_configured": bool(asr_key.strip()),
        "dashscope_api_key_masked": _masked_key(dashscope_key),
        "dashscope_api_key_configured": bool(dashscope_key.strip()),
        "preset_catalog": [
            {"id": "browser", "label": "浏览器原生语音"},
            {"id": "openai_compatible", "label": "OpenAI 兼容 ASR"},
            {"id": "dashscope", "label": "阿里云 DashScope ASR"},
            {"id": "local_sensevoice", "label": "本地 SenseVoice / FunASR"},
        ],
        "available_voices": list(_CURATED_TTS_VOICES),
    }


def _store_speech_config(user, config: dict[str, Any]) -> None:
    preferences = dict(user.preferences) if isinstance(user.preferences, dict) else {}
    preferences[_SPEECH_CONFIG_KEY] = config
    user.preferences = preferences


@router.get("/ai-status")
async def get_ai_status(request: Request, user: CurrentUser) -> dict[str, Any]:
    settings = get_settings()
    custom = next(
        (
            profile
            for profile in _llm_config(user)["profiles"]
            if profile.get("id") == _llm_config(user)["active_profile_id"]
        ),
        None,
    )
    if custom is not None:
        resolved: ResolvedLLM = resolve_user_llm(user, settings)
        llm_provider = resolved.provider_kind
        llm_host = resolved.base_url_host
        model_fast = resolved.model_fast
        model_strong = resolved.model_strong
        active_profile_id = resolved.profile_id
        active_profile_name = resolved.profile_name
        api_key_configured = bool(str(custom.get("api_key", "")).strip())
    else:
        llm_provider = settings.llm_provider
        llm_host = urlparse(settings.llm_base_url).hostname or ""
        model_fast = settings.llm_model_fast
        model_strong = settings.llm_model_strong
        active_profile_id = "default"
        active_profile_name = "系统默认模型"
        api_key_configured = bool(settings.llm_api_key.get_secret_value().strip())
    return success_response(
        {
            "llm_provider": llm_provider,
            "llm_host": llm_host,
            "llm_model_fast": model_fast,
            "llm_model_strong": model_strong,
            "llm_api_key_configured": api_key_configured,
            "speech_provider": settings.speech_provider,
            "embedding_model": settings.embedding_model,
            "embedding_dim": settings.embedding_dim,
            "demo_mode": settings.demo_mode,
            "active_profile_id": active_profile_id,
            "active_profile_name": active_profile_name,
            "custom_profiles_count": len(_llm_config(user)["profiles"]),
        },
        request_id=request.state.request_id,
    )


@router.get("/models")
async def list_models(request: Request, user: CurrentUser) -> dict[str, Any]:
    data = _models_data(user)
    return success_response(data, request_id=request.state.request_id)


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create_model(
    body: ModelProfileCreate,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    config = _llm_config(user)
    now = datetime.now(UTC).isoformat()
    model_fast = body.model_fast.strip()
    profile = {
        "id": str(uuid4()),
        "name": body.name.strip(),
        "base_url": _normalize_base_url(body.base_url),
        "api_key": body.api_key or "",
        "model_fast": model_fast,
        "model_strong": (body.model_strong or model_fast).strip(),
        "reasoning_effort": body.reasoning_effort,
        "created_at": now,
        "updated_at": now,
    }
    config["profiles"].append(profile)
    if body.set_active:
        config["active_profile_id"] = profile["id"]
    _save_llm_config(user, config)
    await db.commit()
    data = _models_data(user)
    return success_response(data, request_id=request.state.request_id)


@router.patch("/models/{profile_id}")
async def update_model(
    profile_id: str,
    body: ModelProfilePatch,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    config = _llm_config(user)
    profile = next((item for item in config["profiles"] if item.get("id") == profile_id), None)
    if profile is None:
        raise APIError(404, 40401, "模型配置不存在")
    values = body.model_dump(exclude_unset=True)
    if values.get("api_key") is None:
        values.pop("api_key", None)
    for key, value in values.items():
        if key == "base_url":
            if value is None:
                raise APIError(400, 40001, "base_url 不能为空")
            value = _normalize_base_url(value)
        elif key in {"name", "model_fast"} and value is None:
            raise APIError(400, 40001, f"{key} 不能为空")
        elif key in {"name", "model_fast", "model_strong"} and value is not None:
            value = value.strip()
            if not value:
                raise APIError(400, 40001, f"{key} 不能为空")
        if key == "model_strong" and value is None:
            value = profile["model_fast"]
        profile[key] = value
    profile["updated_at"] = datetime.now(UTC).isoformat()
    _save_llm_config(user, config)
    await db.commit()
    data = _models_data(user)
    return success_response(data, request_id=request.state.request_id)


@router.delete("/models/{profile_id}")
async def delete_model(
    profile_id: str,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    config = _llm_config(user)
    remaining = [item for item in config["profiles"] if item.get("id") != profile_id]
    if len(remaining) == len(config["profiles"]):
        raise APIError(404, 40401, "模型配置不存在")
    config["profiles"] = remaining
    if config["active_profile_id"] == profile_id:
        config["active_profile_id"] = "default"
    _save_llm_config(user, config)
    await db.commit()
    data = _models_data(user)
    return success_response(data, request_id=request.state.request_id)


@router.post("/models/active")
async def set_active_model(
    body: ActiveProfileBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    config = _llm_config(user)
    if body.profile_id != "default" and not any(
        profile.get("id") == body.profile_id for profile in config["profiles"]
    ):
        raise APIError(404, 40401, "模型配置不存在")
    config["active_profile_id"] = body.profile_id
    _save_llm_config(user, config)
    await db.commit()
    data = _models_data(user)
    return success_response(data, request_id=request.state.request_id)


@router.post("/ai-ping")
async def ping_ai_provider(
    request: Request,
    user: CurrentUser,
    body: AiPingBody | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    body = body or AiPingBody()
    if (
        body.profile_id
        and body.profile_id != "default"
        and not any(
            profile.get("id") == body.profile_id for profile in _llm_config(user)["profiles"]
        )
    ):
        raise APIError(404, 40401, "模型配置不存在")
    resolved = resolve_user_llm(user, settings, profile_id=body.profile_id)
    provider = resolved.provider
    model = resolved.model_fast
    provider_kind = resolved.provider_kind
    if body.base_url is not None and body.model is not None:
        normalized = _normalize_base_url(body.base_url)
        provider = OpenAICompatibleProvider(
            base_url=normalized,
            api_key=body.api_key or "",
            default_model=body.model,
        )
        model = body.model
        provider_kind = "openai_compatible"
    started = time.perf_counter()
    try:
        reply = await provider.complete(
            [
                {"role": "system", "content": "用不超过 15 个字简短回复连通性测试。"},
                {"role": "user", "content": "请回复：LockOffer 模型服务正常"},
            ],
            model=model,
            temperature=0.0,
        )
        result = {
            "ok": True,
            "provider": provider_kind,
            "model": model,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "reply_preview": reply.strip()[:120],
        }
    except Exception:
        result = {
            "ok": False,
            "provider": provider_kind,
            "model": model,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "error": "Provider request failed. Check the model profile and provider availability.",
        }
    return success_response(result, request_id=request.state.request_id)


@router.get("/speech")
async def get_speech_settings(request: Request, user: CurrentUser) -> dict[str, Any]:
    config = _speech_config_public(user)
    if trial_voice.rate():
        config["trial_seconds"] = await run_in_threadpool(trial_voice.remaining,user.id)
    return success_response(config,request_id=request.state.request_id)


@router.put("/speech")
async def update_speech_settings(
    body: SpeechConfigBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    if (body.qwen_dictation or body.qwen_read_aloud) and not get_settings().qwen_available(user.id):
        raise APIError(403, 40301, "当前账号未开通千问实时语音")
    config = resolve_user_speech_config(user)
    values = body.model_dump(exclude_unset=True)
    clear_asr_key = values.pop("clear_asr_api_key", False)
    clear_dashscope_key = values.pop("clear_dashscope_api_key", False)
    for key in ("asr_api_key", "dashscope_api_key"):
        value = values.pop(key, None)
        if value is not None and value.strip():
            config[key] = value.strip()
    if clear_asr_key:
        config["asr_api_key"] = ""
    if clear_dashscope_key:
        config["dashscope_api_key"] = ""
    for key, value in values.items():
        if value is not None:
            config[key] = value
    _store_speech_config(user, config)
    await db.commit()
    return success_response(_speech_config_public(user), request_id=request.state.request_id)
