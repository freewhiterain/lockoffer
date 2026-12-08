from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Request

from app.api.v1.auth import CurrentUser
from app.core.config import get_settings
from app.core.responses import success_response
from app.providers.llm import create_llm_provider

router = APIRouter()


@router.get("/ai-status")
async def get_ai_status(request: Request, user: CurrentUser) -> dict[str, Any]:
    del user
    settings = get_settings()
    parsed = urlparse(settings.llm_base_url)
    return success_response(
        {
            "llm_provider": settings.llm_provider,
            "llm_host": parsed.hostname or "",
            "llm_model_fast": settings.llm_model_fast,
            "llm_model_strong": settings.llm_model_strong,
            "llm_api_key_configured": bool(settings.llm_api_key.get_secret_value().strip()),
            "speech_provider": settings.speech_provider,
            "embedding_model": settings.embedding_model,
            "embedding_dim": settings.embedding_dim,
            "demo_mode": settings.demo_mode,
        },
        request_id=request.state.request_id,
    )


@router.post("/ai-ping")
async def ping_ai_provider(request: Request, user: CurrentUser) -> dict[str, Any]:
    del user
    settings = get_settings()
    provider = create_llm_provider(settings)
    started = time.perf_counter()
    try:
        reply = await provider.complete(
            [
                {"role": "system", "content": "用不超过 15 个字简短回复连通性测试。"},
                {"role": "user", "content": "请回复：LockOffer 模型服务正常"},
            ],
            model=settings.llm_model_fast,
            temperature=0.0,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        return success_response(
            {
                "ok": True,
                "provider": settings.llm_provider,
                "model": settings.llm_model_fast,
                "latency_ms": elapsed_ms,
                "reply_preview": reply.strip()[:120],
            },
            request_id=request.state.request_id,
        )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        return success_response(
            {
                "ok": False,
                "provider": settings.llm_provider,
                "model": settings.llm_model_fast,
                "latency_ms": elapsed_ms,
                "error": str(exc)[:200],
            },
            request_id=request.state.request_id,
        )
