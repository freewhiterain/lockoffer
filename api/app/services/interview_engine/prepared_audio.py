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
    expires_at: float = 0

    def cancel(self) -> None:
        if self.task is not None and not self.task.done() and not self.task.cancelling():
            self.task.cancel()


class PreparedStreams:
    """One short-lived optional connection per user per pool. A miss uses a new socket."""

    # Leave time for a cold handshake and first audio within the browser's deadline.
    _WAIT_SECONDS = 3.0

    def __init__(
        self,
        *,
        model: str = TTS_MODEL,
        lifetime: float = 6.0,
        capacity: int = 8,
        dictations: "PreparedStreams | None" = None,
    ):
        self._model = model
        self._dictations = dictations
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
        slot.task = asyncio.create_task(self._open(slot, factory, uid, resume))

        def retired(_: asyncio.Task) -> None:
            # Also covers cancellation before the coroutine first ran.
            slot.ready.set()
            if self._pending.get(uid) is slot:
                del self._pending[uid]

        slot.task.add_done_callback(retired)
        return slot

    async def _unused_dictation(self, uid: UUID, key: PromptKey | None) -> QwenStream | None:
        # A typed reply may arrive while the microphone handshake is still in flight.
        # Claim it through the same single-use path as a real recording.
        if key is None or self._dictations is None or self._model != TTS_MODEL:
            return None
        idle = self._dictations._pending.get(uid)
        if idle is None or idle.target != key:
            return None
        # Never extend an existing reservation past its original idle deadline.
        if idle.reader and idle.expires_at < asyncio.get_running_loop().time() + self._lifetime:
            return None
        reader = await self._dictations.take(uid, key)
        if reader is not None:
            if reader.reserve_for_playback():
                return reader
            await reader.aclose()
        return None

    async def _open(
        self,
        slot: Preparation,
        factory: Callable[[], QwenStream],
        uid: UUID,
        source: PromptKey | None,
    ) -> None:
        try:
            # Claim inside the owning coroutine so early cancellation cannot leak a socket.
            idle = await self._unused_dictation(uid, source)
            reader = idle or factory()
            try:
                if idle is None:
                    await reader.preconnect(self._model)
                slot.reader = reader
                slot.expires_at = asyncio.get_running_loop().time() + self._lifetime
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
        # A microphone that has already claimed this handshake takes precedence.
        slot.target = None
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
        if (
            slot.task is None
            or slot.task.cancelling()
            or slot.expires_at <= asyncio.get_running_loop().time()
        ):
            slot.cancel()
            return None
        reader, slot.reader = slot.reader, None
        if reader is not None:
            slot.cancel()
        return reader

    async def close(self) -> None:
        pending = list(self._pending.values())
        for slot in pending:
            slot.cancel()
        await asyncio.gather(*(s.task for s in pending if s.task), return_exceptions=True)


prepared_dictations = PreparedStreams(model=ASR_MODEL, lifetime=15)
prepared_readers = PreparedStreams(dictations=prepared_dictations)
