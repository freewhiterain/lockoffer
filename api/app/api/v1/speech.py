from __future__ import annotations

import re
import time
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.auth import CurrentUser
from app.core.config import get_settings
from app.core.responses import APIError, success_response
from app.providers.speech import (
    DEFAULT_USER_SPEECH_CONFIG,
    create_user_asr_provider,
    resolve_user_speech_config,
    synthesize_edge_tts,
)

router = APIRouter()
MAX_ASR_AUDIO_BYTES = 25 * 1024 * 1024
_SAFE_VOICE_ID = re.compile(r"^[A-Za-z0-9-]+$")


class TTSBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=2000)
    voice: str | None = Field(default=None, max_length=100)
    rate: str | None = Field(default=None, max_length=20)


@router.post("/tts")
async def text_to_speech(body: TTSBody, user: CurrentUser) -> Response:
    config = resolve_user_speech_config(user)
    voice = body.voice or config.get("tts_voice") or DEFAULT_USER_SPEECH_CONFIG["tts_voice"]
    rate = body.rate or config.get("tts_rate") or DEFAULT_USER_SPEECH_CONFIG["tts_rate"]
    if not _SAFE_VOICE_ID.fullmatch(voice):
        raise APIError(400, 40001, "语音音色 ID 无效")
    try:
        audio = await synthesize_edge_tts(body.text, voice=voice, rate=rate)
    except Exception as error:
        raise APIError(503, 50301, "语音合成服务暂不可用，已切换浏览器朗读") from error
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/transcribe")
async def transcribe_audio(
    request: Request,
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    provider: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    audio = await file.read(MAX_ASR_AUDIO_BYTES + 1)
    if not audio:
        raise APIError(400, 40011, "音频文件不能为空")
    if len(audio) > MAX_ASR_AUDIO_BYTES:
        raise APIError(413, 41301, "音频文件不能超过 25 MiB")

    config = resolve_user_speech_config(user)
    provider_name = provider or config["asr_provider"]
    if provider_name not in {"browser", "openai_compatible", "dashscope", "local_sensevoice"}:
        raise APIError(400, 40001, "不支持的语音识别服务")
    if provider_name == "browser":
        raise APIError(
            400,
            40010,
            "当前为浏览器原生语音模式，请在浏览器直接识别或在设置页切换云端/本地 ASR",
        )

    provider_user = user
    if provider_name != config["asr_provider"]:
        preferences = dict(user.preferences) if isinstance(user.preferences, dict) else {}
        provider_config = dict(config)
        provider_config["asr_provider"] = provider_name
        preferences["_speech_config"] = provider_config
        provider_user = type("SpeechConfigUser", (), {"preferences": preferences})()
    filename = (file.filename or "recording.wav").replace("\\", "/").rsplit("/", 1)[-1]
    started = time.perf_counter()
    try:
        asr_provider = create_user_asr_provider(provider_user, get_settings())
        segments = await asr_provider.transcribe(
            audio,
            filename=filename or "recording.wav",
            content_type=file.content_type or "application/octet-stream",
        )
    except Exception as error:
        raise APIError(503, 50302, "语音识别服务暂不可用") from error
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    full_text = "\n".join(segment.text.strip() for segment in segments if segment.text.strip())
    model_key = {
        "openai_compatible": "asr_model",
        "dashscope": "dashscope_model",
        "local_sensevoice": "local_asr_model",
    }[provider_name]
    return success_response(
        {
            "text": full_text,
            "provider": provider_name,
            "model": config[model_key],
            "latency_ms": elapsed_ms,
            "segments": [segment.model_dump() for segment in segments],
        },
        request_id=request.state.request_id,
    )
