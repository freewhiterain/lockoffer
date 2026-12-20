"""Overlap credential-only speech handshakes with grading or question playback."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from app.providers.qwen_stream import ASR_MODEL, TTS_MODEL, QwenStream, SpeechStreamError

# The worker never retains the question, answer, access token or a synthesized recording.
PromptKey = tuple[UUID, UUID, int]  # session, turn, follow-up index


@dataclass
class Preparation:
    ready: asyncio.Event
    task: asyncio.Task[None] | None = None
    source: PromptKey | None = None
    target: PromptKey | None = None
    reader: QwenStream | None = None

    def cancel(self) -> None:
        if self.task is not None and not self.task.done() and not self.task.cancelling():
            self.task.cancel()


class PreparedStreams:
    """One short-lived optional connection per user per pool. A miss uses a new socket."""

    # Leave time for a cold handshake and first audio within the browser's deadline.
    _WAIT_SECONDS = 3.0

    def __init__(self, *, model: str = TTS_MODEL, lifetime: float = 6.0, capacity: int = 8):
        self._model = model
        self._pending: dict[UUID, Preparation] = {}
        self._lifetime = lifetime
        self._capacity = capacity

    def start(
        self,
        uid: UUID,
        factory: Callable[[], QwenStream],
        *,
        resume: PromptKey | None = None,
    ) -> Preparation | None:
        # A finish frame can start the handshake, but only grading this exact
        # answer may adopt it. Playback still needs a committed target.
        existing = self._pending.get(uid)
        if existing and resume is not None and existing.source == resume:
            existing.source = None
            return existing
        if uid in self._pending or len(self._pending) >= self._capacity:
            return None
        slot = Preparation(asyncio.Event())
        self._pending[uid] = slot
        slot.task = asyncio.create_task(self._open(slot, factory))

        def retired(_: asyncio.Task) -> None:
            # Also covers cancellation before the coroutine first ran.
            slot.ready.set()
            if self._pending.get(uid) is slot:
                del self._pending[uid]

        slot.task.add_done_callback(retired)
        return slot

    async def _open(self, slot: Preparation, factory: Callable[[], QwenStream]) -> None:
        try:
            reader = factory()
            try:
                await reader.preconnect(self._model)
                slot.reader = reader
                slot.ready.set()
                await asyncio.sleep(self._lifetime)
            finally:
                # take() clears the reader before cancelling the idle timer.
                if slot.reader is not None or not slot.ready.is_set():
                    slot.reader = None
                    await reader.aclose()
        except (SpeechStreamError, TimeoutError):
            # No task was started. Do not fail the answer or retry a paid operation.
            return

    async def take(self, uid: UUID, key: PromptKey) -> QwenStream | None:
        slot = self._pending.get(uid)
        if slot is None or slot.target != key:
            return None
        # A fast navigation or evaluation can finish before the handshake.
        try:
            async with asyncio.timeout(self._WAIT_SECONDS):
                await slot.ready.wait()
        except TimeoutError:
            # Only a credential handshake is in flight. Never retry a speech task.
            slot.cancel()
            return None
        except asyncio.CancelledError:
            slot.cancel()
            raise
        reader, slot.reader = slot.reader, None
        if reader is not None:
            slot.cancel()
        return reader

    async def close(self) -> None:
        pending = list(self._pending.values())
        for slot in pending:
            slot.cancel()
        await asyncio.gather(*(s.task for s in pending if s.task), return_exceptions=True)


prepared_readers = PreparedStreams()
prepared_dictations = PreparedStreams(model=ASR_MODEL, lifetime=15)
