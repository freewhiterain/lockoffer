"""One short-lived DashScope task per recording or question. No automatic retries."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

ASR_MODEL = "qwen-audio-3.1-asr-flash-streaming"
TTS_MODEL = "qwen-audio-3.1-tts-flash"
TTS_VOICE = "xieshurou_v3.1"
_HOST = "dashscope.aliyuncs.com"
_IO_TIMEOUT = 15
_ASR_FINISH_TIMEOUT = 15
_TTS_TIMEOUT = 60
_MAX_TTS_BYTES = 180 * 24000 * 2
_USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "duration", "characters")
logger = logging.getLogger(__name__)
# Even with application-wide debug logging, don't trace wire frames or bearer headers.
_wire_logger = logging.Logger("qwen.transport", level=logging.CRITICAL + 1)
T = TypeVar("T")


class SpeechStreamError(RuntimeError):
    """Only local, non-sensitive descriptions may leave this adapter."""


@dataclass(frozen=True)
class TranscriptUpdate:
    text: str
    confirmed: str
    final: bool = False


class _Header(BaseModel):
    task_id: str
    event: Literal["task-started", "result-generated", "task-finished", "task-failed"]


class _Payload(BaseModel):
    output: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None


class _Event(BaseModel):
    header: _Header
    payload: _Payload = Field(default_factory=_Payload)


class _Sentence(BaseModel):
    sentence_id: int = Field(ge=1, le=10000)
    text: str = Field(max_length=10000)
    sentence_end: bool
    heartbeat: bool = False


@dataclass
class _Metrics:
    model: str
    task_id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=time.monotonic)
    preconnect_ms: int | None = None
    connected_ms: int | None = None
    ready_ms: int | None = None
    first_ms: int | None = None
    finish_ms: int | None = None
    audio_bytes: int = 0
    usage: dict[str, int] | None = None
    status: str = "cancelled"

    def elapsed(self) -> int:
        return round((time.monotonic() - self.started) * 1000)

    def observe_usage(self, payload: _Payload) -> None:
        # Usage is cumulative. The same counts can also appear under output.
        raw = payload.usage or (payload.output or {}).get("usage")
        if isinstance(raw, dict):
            counts = {k: raw[k] for k in _USAGE_FIELDS if type(raw.get(k)) is int and raw[k] >= 0}
            if counts:
                self.usage = counts

    def report(self) -> None:
        total = self.elapsed()
        stats = {
            "task_id": self.task_id,
            "model": self.model,
            "status": self.status,
            "usage": self.usage,
            "audio_ms": self.audio_bytes // (32 if self.model == ASR_MODEL else 48),
            "preconnected": self.preconnect_ms is not None,
            "preconnect_ms": self.preconnect_ms,
            "connected_ms": self.connected_ms,
            "ready_ms": self.ready_ms,
            "first_ms": self.first_ms,
            "total_ms": total,
            "after_input_ms": total - self.finish_ms if self.finish_ms is not None else None,
        }
        logger.info("Speech task %s", stats, extra={"speech": stats})


async def _io(operation: Awaitable[T], deadline: float | None = None) -> T:
    try:
        timeout = _IO_TIMEOUT if deadline is None else min(_IO_TIMEOUT, deadline - time.monotonic())
        async with asyncio.timeout(timeout):
            result = await operation
            # Queued frames can return synchronously, without letting the timer run.
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError
            return result
    except (OSError, WebSocketException, ValueError):
        raise SpeechStreamError("Speech connection failed or timed out") from None


class _Task:
    def __init__(self, socket: ClientConnection, metrics: _Metrics) -> None:
        self.socket = socket
        self.metrics = metrics
        self.deadline: float | None = None

    async def command(self, action: str, payload: dict) -> None:
        header = {"action": action, "task_id": self.metrics.task_id, "streaming": "duplex"}
        await _io(self.socket.send(json.dumps({"header": header, "payload": payload})))

    async def receive(self) -> _Event | bytes:
        frame = await _io(self.socket.recv(), self.deadline)
        if isinstance(frame, bytes):
            return frame
        try:
            event = _Event.model_validate_json(frame, strict=True)
        except ValidationError:
            raise SpeechStreamError("Invalid speech event") from None
        if event.header.task_id != self.metrics.task_id:
            raise SpeechStreamError("Mismatched speech task")
        self.metrics.observe_usage(event.payload)
        if event.header.event == "task-failed":
            raise SpeechStreamError("Speech provider rejected the task")
        return event

    async def start(self) -> None:
        asr = self.metrics.model == ASR_MODEL
        await self.command(
            "run-task",
            {
                "task_group": "audio",
                "task": "asr" if asr else "tts",
                "function": "recognition" if asr else "SpeechSynthesizer",
                "model": self.metrics.model,
                "parameters": {"format": "pcm", "sample_rate": 16000, "heartbeat": True}
                if asr
                else {
                    "text_type": "PlainText",
                    "voice": TTS_VOICE,
                    "format": "pcm",
                    "sample_rate": 24000,
                },
                "input": {},
            },
        )
        event = await self.receive()
        if isinstance(event, bytes) or event.header.event != "task-started":
            raise SpeechStreamError("Expected speech task confirmation")
        self.metrics.ready_ms = self.metrics.elapsed()

    async def finish(self) -> None:
        if self.deadline is not None:
            raise SpeechStreamError("Speech input already finished")
        # Bound the tail even when heartbeats or metadata keep arriving.
        self.deadline = (
            time.monotonic() + _ASR_FINISH_TIMEOUT
            if self.metrics.model == ASR_MODEL
            else self.metrics.started + _TTS_TIMEOUT
        )
        self.metrics.finish_ms = self.metrics.elapsed()
        await self.command("finish-task", {"input": {}})

    async def results(self) -> AsyncIterator[bytes | dict]:
        while True:
            event = await self.receive()
            if isinstance(event, bytes):
                yield event
            elif event.header.event == "result-generated":
                yield event.payload.output or {}
            elif event.header.event == "task-finished" and self.deadline is not None:
                return
            else:
                raise SpeechStreamError("Unexpected speech event")


class _Transcript:
    def __init__(self) -> None:
        self.sentences: dict[int, _Sentence] = {}

    def update(self, output: dict) -> TranscriptUpdate | None:
        raw = output.get("sentence")
        if isinstance(raw, dict) and raw.get("heartbeat") is True:
            return None
        try:
            sentence = _Sentence.model_validate(raw, strict=True)
        except ValidationError:
            raise SpeechStreamError("Invalid dictation sentence") from None
        current = self.sentences.get(sentence.sentence_id)
        if current == sentence:
            return None
        if current and current.sentence_end:
            raise SpeechStreamError("Unexpected edit to a completed sentence")
        self.sentences[sentence.sentence_id] = sentence
        if not current and not sentence.text:
            return None
        return self.snapshot()

    def snapshot(self, *, final: bool = False) -> TranscriptUpdate:
        ordered = [self.sentences[i] for i in sorted(self.sentences)]
        text = "".join(s.text for s in ordered)
        if len(text) > 10000:
            raise SpeechStreamError("Transcript exceeds answer length limit")
        if final and (
            not text.strip()
            or len(ordered) != ordered[-1].sentence_id
            or not all(s.sentence_end for s in ordered)
        ):
            raise SpeechStreamError("No complete transcript")
        return TranscriptUpdate(text, "".join(s.text for s in ordered if s.sentence_end), final)


class Dictation:
    """The caller owns one audio sender and one concurrent transcript reader."""

    def __init__(self, task: _Task) -> None:
        self._task = task
        self._reading = False

    async def send_audio(self, data: bytes) -> None:
        if (
            self._task.deadline is not None
            or not isinstance(data, bytes)
            or not data
            or len(data) % 2
        ):
            raise SpeechStreamError("Invalid or late PCM frame")
        await _io(self._task.socket.send(data))
        self._task.metrics.audio_bytes += len(data)

    async def finish(self) -> None:
        if not self._task.metrics.audio_bytes:
            raise SpeechStreamError("Empty dictation")
        await self._task.finish()

    async def __aiter__(self) -> AsyncIterator[TranscriptUpdate]:
        if self._reading:
            raise SpeechStreamError("Dictation already has a reader")
        self._reading = True
        transcript = _Transcript()
        metrics = self._task.metrics
        async for output in self._task.results():
            if isinstance(output, bytes):
                raise SpeechStreamError("Unexpected binary dictation result")
            update = transcript.update(output)
            if update is not None:
                if metrics.first_ms is None:
                    metrics.first_ms = metrics.elapsed()
                yield update
        final = transcript.snapshot(final=True)
        metrics.status = "completed"
        yield final


def _split_pcm(audio: bytes, *, first: bool) -> tuple[bytes, bytes]:
    """Keep a partial 16-bit sample or possible file header until the next frame."""
    if first:
        if audio.startswith((b"RIFF", b"ID3")):
            raise SpeechStreamError("Expected raw PCM")
        if b"RIFF".startswith(audio) or b"ID3".startswith(audio):
            return b"", audio
    size = len(audio) - len(audio) % 2
    return audio[:size], audio[size:]


async def _close_socket(socket: ClientConnection, *, quick: bool = False) -> None:
    # Bound the whole closing handshake, including a blocked write.
    try:
        async with asyncio.timeout(0.1 if quick else 1.2):
            await socket.close()
    except asyncio.CancelledError:
        socket.transport.abort()
        raise
    except (OSError, WebSocketException):
        socket.transport.abort()


class QwenStream:
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key.strip()
        if not self._api_key or not self._api_key.isascii() or not self._api_key.isprintable():
            raise SpeechStreamError("Missing or invalid speech credential")
        self._prepared: tuple[ClientConnection, int, str] | None = None
        self._preparing = False
        self._closed = False

    async def _connect(self) -> ClientConnection:
        # An explicit host prevents redirects to another origin.
        return await _io(
            connect(
                f"wss://{_HOST}/api-ws/v1/inference",
                host=_HOST,
                additional_headers={"Authorization": "Bearer " + self._api_key},
                open_timeout=10,
                close_timeout=1,
                proxy=None,
                compression=None,
                logger=_wire_logger,
            )
        )

    async def preconnect(self, model: str = TTS_MODEL) -> None:
        """Authenticate a socket without starting a task or sending text or audio."""
        if self._closed or self._preparing or self._prepared is not None:
            raise SpeechStreamError("Cannot prepare another speech connection")
        self._preparing = True
        try:
            started = time.monotonic()
            socket = await self._connect()
            if self._closed:
                await _close_socket(socket)
                raise SpeechStreamError("Speech connection was released")
            self._prepared = socket, round((time.monotonic() - started) * 1000), model
        finally:
            self._preparing = False

    def reserve_for_playback(self) -> bool:
        """Only the credential handshake is shared. A started task can never switch models."""
        if self._closed or self._prepared is None:
            return False
        socket, elapsed, model = self._prepared
        if model != ASR_MODEL or socket.close_code is not None:
            return False
        self._prepared = socket, elapsed, TTS_MODEL
        return True

    async def aclose(self) -> None:
        """Release an unused connection. A stream that claimed it owns its cleanup."""
        self._closed = True
        prepared, self._prepared = self._prepared, None
        if prepared is not None:
            await _close_socket(prepared[0])

    @asynccontextmanager
    async def _task(self, model: str) -> AsyncIterator[_Task]:
        if self._closed or self._preparing:
            raise SpeechStreamError("Speech connection is unavailable")
        # Start the deadline and latency clock at consumption, excluding any idle time.
        metrics = _Metrics(model)
        socket = None
        try:
            if self._prepared is not None and self._prepared[2] == model:
                socket, metrics.preconnect_ms, _ = self._prepared
                self._prepared = None
                # A server may expire an idle handshake before our local timeout.
                # Only replace a socket before attempting the first run-task.
                if socket.close_code is not None:
                    await _close_socket(socket)
                    socket = None
                    metrics.preconnect_ms = None
            if socket is None:
                socket = await self._connect()
            metrics.connected_ms = metrics.elapsed()
            task = _Task(socket, metrics)
            await task.start()
            yield task
        except SpeechStreamError:
            metrics.status = "failed"
            raise
        finally:
            metrics.report()
            if socket is not None:
                # A confirmed, validated synthesis has no remaining PCM to read.
                # Avoid holding HTTP EOF and the playback slot for an idle peer.
                played = model == TTS_MODEL and metrics.status == "completed"
                await _close_socket(socket, quick=played or metrics.status == "cancelled")

    @asynccontextmanager
    async def dictation(self) -> AsyncIterator[Dictation]:
        async with self._task(ASR_MODEL) as task:
            yield Dictation(task)

    async def read_aloud(self, text: str) -> AsyncIterator[bytes]:
        """Stream mono signed little-endian PCM at 24 kHz, preserving sample boundaries."""
        if not text.strip() or len(text) > 2000:
            raise SpeechStreamError("Invalid question length")
        async with self._task(TTS_MODEL) as task:
            await task.command("continue-task", {"input": {"text": text}})
            await task.finish()
            metrics = task.metrics
            carry = b""
            async for frame in task.results():
                if not isinstance(frame, bytes) or not frame:
                    continue
                metrics.audio_bytes += len(frame)
                if metrics.audio_bytes > _MAX_TTS_BYTES:
                    raise SpeechStreamError("Speech audio exceeds limit")
                audio, carry = _split_pcm(carry + frame, first=metrics.first_ms is None)
                if audio:
                    if metrics.first_ms is None:
                        metrics.first_ms = metrics.elapsed()
                    yield audio
            if carry or not metrics.audio_bytes:
                raise SpeechStreamError("Incomplete synthesis result")
            metrics.status = "completed"
