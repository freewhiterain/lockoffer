"""A dictation socket produces a draft. Playback reads one stored interview prompt."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from contextlib import aclosing
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.types import Message, Receive, Scope, Send

from app.api.v1.auth import CurrentUser, Database, get_current_user
from app.core.config import get_settings, model_scope
from app.core.responses import APIError
from app.models import User
from app.providers.qwen_stream import Dictation, QwenStream, SpeechStreamError
from app.providers.speech import resolve_user_speech_config
from app.services.interview_engine.media import MediaSlots, current_prompt
from app.services.interview_engine.prepared_audio import (
    Preparation,
    PromptKey,
    prepared_dictations,
    prepared_readers,
)

router = APIRouter(prefix="/sessions/{session_id}/turns/{turn_id}")
slots = MediaSlots()
_SEND_TIMEOUT = 10


class PromptVersion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_followup_index: int = Field(ge=0)


class PlaybackRequest(PromptVersion):
    prepare_dictation: bool = False


class Start(PromptVersion):
    access_token: str = Field(min_length=1, max_length=4096)


class Finish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: Literal["finish"]
    prepare_read_aloud: bool = Field(default=False, strict=True)


async def _until_one_finishes(*operations: Coroutine[Any, Any, None]) -> None:
    """Cancel upstream work on disconnect, including while awaiting the first result."""
    tasks = [asyncio.create_task(op) for op in operations]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def _provider() -> QwenStream:
    return QwenStream(api_key=get_settings().dashscope_api_key.get_secret_value())


PrepareReader = Callable[[], Preparation | None]


def playback_preparation(user: User, source: PromptKey | None = None) -> PrepareReader | None:
    uid = user.id
    if (
        not get_settings().qwen_available(uid)
        or not resolve_user_speech_config(user)["qwen_read_aloud"]
    ):
        return None
    return lambda: prepared_readers.start(uid, _provider, resume=source)


async def _receive(socket: WebSocket, timeout: int) -> dict:
    async with asyncio.timeout(timeout):
        message = await socket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message["code"])
    return message


async def _write(operation: Coroutine[Any, Any, None]) -> None:
    try:
        async with asyncio.timeout(_SEND_TIMEOUT):
            await operation
    except OSError:
        # Includes TimeoutError. Never try to report an error over a stalled socket.
        raise WebSocketDisconnect(code=1006) from None


async def _authorize(
    socket: WebSocket, db: Database, session_id: UUID, turn_id: UUID
) -> tuple[UUID, PromptKey, PrepareReader | None]:
    raw = (await _receive(socket, 5)).get("text")
    if not raw or len(raw) > 8192:
        raise APIError(400, 40001, "请先发送听写授权")
    start = Start.model_validate_json(raw)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=start.access_token)
    user = await get_current_user(credentials, db)
    uid = user.id
    with model_scope(uid):
        prepare = playback_preparation(user)
        await current_prompt(
            db, user, session_id, turn_id, start.expected_followup_index, "qwen_dictation"
        )
    return uid, (session_id, turn_id, start.expected_followup_index), prepare


@dataclass
class AudioBudget:
    """16 kHz signed mono PCM, with two seconds of jitter allowance."""

    started: float = field(default_factory=monotonic)
    size: int = 0
    packets: int = 0

    def account(self, data: bytes) -> None:
        if not data or len(data) % 2 or len(data) > 6400:
            raise APIError(400, 40001, "无效的录音片段")
        self.size += len(data)
        self.packets += 1
        seconds = monotonic() - self.started
        if self.size > 32000 * 180 or seconds > 183:
            raise APIError(413, 41301, "单次听写最长 3 分钟")
        if self.size > 32000 * (seconds + 2) or self.packets > 50 * (seconds + 2):
            raise APIError(429, 42901, "录音发送过快，请重新录音")


class LiveDraft:
    def __init__(self, socket: WebSocket, target: PromptKey, prepare: PrepareReader | None):
        self.socket = socket
        self.target = target
        self.prepare = prepare
        self.stream: Dictation | None = None

    async def listen(self) -> None:
        budget = None
        while True:
            frame = await _receive(self.socket, 10 if self.stream else 15)
            if not self.stream:
                raise APIError(400, 40001, "请等待听写服务就绪")
            budget = budget or AudioBudget()
            data = frame.get("bytes")
            if data is None:
                await self._finish(frame, budget)
                return
            budget.account(data)
            await self.stream.send_audio(data)

    async def _finish(self, frame: dict, budget: AudioBudget) -> None:
        raw = frame.get("text")
        if not raw or len(raw) > 128 or not budget.size or not self.stream:
            raise APIError(400, 40001, "没有可用录音")
        request = Finish.model_validate_json(raw)
        await self.stream.finish()
        if request.prepare_read_aloud and self.prepare:
            slot = self.prepare()
            if slot:
                slot.source = self.target
        # Stay responsive to cancellation until the upstream confirms the whole task.
        await _receive(self.socket, 15)
        raise APIError(400, 40001, "本次听写已结束")

    async def publish(self, uid: UUID) -> None:
        # Authorization, prompt version and slot limits are checked before claiming.
        prepared = await prepared_dictations.take(uid, self.target)
        async with aclosing(prepared or _provider()) as provider, provider.dictation() as stream:
            self.stream = stream
            await _write(self.socket.send_json({"event": "ready"}))
            async for update in stream:
                message = {
                    "event": "final" if update.final else "preview",
                    "confirmed": update.confirmed,
                    "text": update.text,
                }
                await _write(self.socket.send_json(message))
                if update.final:
                    return
            raise SpeechStreamError("Missing final transcript")


async def _dictate(socket: WebSocket, db: Database, session_id: UUID, turn_id: UUID) -> None:
    try:
        uid, target, prepare = await _authorize(socket, db, session_id, turn_id)
        with model_scope(uid), slots.acquire(uid, "qwen_dictation"):
            draft = LiveDraft(socket, target, prepare)
            async with asyncio.timeout(215):
                await _until_one_finishes(draft.listen(), draft.publish(uid))
    except ValidationError:
        code, message = 4400, "听写消息格式无效"
    except APIError as exc:
        code, message = 4000 + exc.status_code, exc.message
    except (TimeoutError, SpeechStreamError):
        code, message = 1011, "实时听写中断，请核对已有文字或重新录音"
    else:
        await _write(socket.close(code=1000))
        return
    await _write(socket.send_json({"event": "error", "message": message}))
    await _write(socket.close(code=code))


@router.websocket("/dictation")
async def dictate(socket: WebSocket, session_id: UUID, turn_id: UUID, db: Database) -> None:
    try:
        await _write(socket.accept())
        await _dictate(socket, db, session_id, turn_id)
    except WebSocketDisconnect:
        return


class QuestionAudio(StreamingResponse):
    def __init__(
        self,
        uid: UUID,
        prompt: str,
        target: PromptKey | None = None,
        *,
        prepare_dictation: bool = False,
        started: float | None = None,
    ):
        self.started = started if started is not None else monotonic()
        self.preparation_ms = 0
        self.uid = uid
        self.prompt = prompt
        self.target = target
        self.prepare_dictation = prepare_dictation
        super().__init__(
            self._audio(),
            media_type="audio/pcm",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    async def _audio(self):
        waiting = monotonic()
        prepared = await prepared_readers.take(self.uid, self.target) if self.target else None
        self.preparation_ms = round(1000 * (monotonic() - waiting))
        try:
            async with aclosing((prepared or _provider()).read_aloud(self.prompt)) as audio:
                async for chunk in audio:
                    yield chunk
        finally:
            if prepared is not None:
                await prepared.aclose()

    async def _send_audio(self, send: Send) -> None:
        # Wait for real audio before sending a 200. An interrupted body must not
        # masquerade as a complete response or contain an error message as PCM.
        with slots.acquire(self.uid, "qwen_read_aloud"):
            if self.prepare_dictation and self.target:
                slot = prepared_dictations.start(self.uid, _provider)
                if slot:
                    slot.target = self.target
            async with aclosing(self.body_iterator) as audio:
                try:
                    first = await anext(audio)
                except (StopAsyncIteration, SpeechStreamError, TimeoutError):
                    raise APIError(503, 50301, "千问朗读暂不可用，请查看文字题目") from None
                first_ms = round(1000 * (monotonic() - self.started))
                self.headers["Server-Timing"] = (
                    f"audio_first;dur={first_ms}, preconnect_wait;dur={self.preparation_ms}"
                )
                await send(
                    {"type": "http.response.start", "status": 200, "headers": self.raw_headers}
                )
                await send({"type": "http.response.body", "body": first, "more_body": True})
                async for chunk in audio:
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b""})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def bounded_send(message: Message) -> None:
            async with asyncio.timeout(_SEND_TIMEOUT):
                await send(message)

        await _until_one_finishes(
            self.listen_for_disconnect(receive), self._send_audio(bounded_send)
        )


@router.post("/read-aloud", response_class=StreamingResponse)
async def read_aloud(
    session_id: UUID, turn_id: UUID, body: PlaybackRequest, user: CurrentUser, db: Database
) -> StreamingResponse:
    started = monotonic()
    uid = user.id
    prepare = body.prepare_dictation and resolve_user_speech_config(user)["qwen_dictation"]
    prompt = await current_prompt(
        db, user, session_id, turn_id, body.expected_followup_index, "qwen_read_aloud"
    )
    return QuestionAudio(
        uid,
        prompt,
        (session_id, turn_id, body.expected_followup_index),
        prepare_dictation=prepare,
        started=started,
    )
