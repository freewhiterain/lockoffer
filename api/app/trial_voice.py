"""Opt-in, prepaid mono PCM dictation for invited interviewees only."""

import asyncio
import io
import os
import wave

from app import budget, trial_transport
from app.core.responses import APIError
from app.providers.speech import DashScopeFileSpeechProvider
from app.services.interview_engine.turn_progress import get_owned_session

BYTES_PER_SECOND = 32000
MAX_SECONDS = 120


def rate() -> int:
    try:
        amount = int(os.getenv("GUARD_ASR_MICRO_PER_SECOND", "0"))
    except ValueError:
        return 0
    return amount if 80 <= amount <= 500000 and os.getenv("GUARD_ASR_KEY", "").strip() else 0


def remaining(uid):
    if not rate() or not trial_transport.configured():
        return 0
    try:
        with budget.transaction() as (db, now):
            ticket = budget.active(db, now, budget.SITE, str(uid))
            if not ticket or budget.paused(db, budget.SITE):
                return 0
            return budget.voice_left(db, ticket["id"])
    except budget.Unavailable:
        return 0


def as_wave(samples: bytes) -> bytes:
    result = io.BytesIO()
    with wave.open(result, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(samples)
    return result.getvalue()


async def transcribe(db, uid, session_id, samples: bytes):
    price = rate()
    if not price or not trial_transport.sponsored(uid):
        raise APIError(403, 40301, "没有可用的语音体验额度")
    if not samples or len(samples) % 2 or len(samples) > MAX_SECONDS * BYTES_PER_SECOND:
        raise APIError(400, 40001, "请录制不超过 120 秒的单声道音频")
    session = await get_owned_session(db, session_id=session_id, user_id=uid)
    if session.status != "active" or not session.is_mock:
        raise APIError(409, 40901, "当前面试已结束")
    await db.commit()
    seconds = (len(samples) + BYTES_PER_SECOND - 1) // BYTES_PER_SECOND
    amount = seconds * price
    try:
        trial = await asyncio.to_thread(budget.lookup, str(uid), str(session_id))
        if not trial:
            raise budget.Unavailable
        charge = await asyncio.to_thread(budget.reserve, trial, amount, seconds=seconds)
    except budget.Unavailable as exc:
        raise APIError(429, 42901, "体验额度不足或已暂停，请切换到文字作答") from exc
    actual = None
    try:
        provider = DashScopeFileSpeechProvider(
            api_key=os.environ["GUARD_ASR_KEY"],
            model="paraformer-v2",
            api_base_url="https://dashscope.aliyuncs.com/api/v1",
        )
        async with asyncio.timeout(150):
            segments = await provider.transcribe(
                as_wave(samples), filename="answer.wav", content_type="audio/wav"
            )
        actual = amount
        return {"text": "\n".join(segment.text for segment in segments), "seconds": seconds}
    except Exception as exc:
        raise APIError(503, 50302, "语音识别暂不可用，已保留本次预留") from exc
    finally:
        await trial_transport.finish(charge, actual)
