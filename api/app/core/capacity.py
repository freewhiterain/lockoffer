"""Loop-local admission limits shared by independently constructed clients."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary


class Capacity:
    def __init__(self, size: int) -> None:
        self.size = size
        self._slots: WeakValueDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            WeakValueDictionary()
        )

    @asynccontextmanager
    async def slot(self, *, wait: float | None = None) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        if (slots := self._slots.get(loop)) is None:
            slots = self._slots[loop] = asyncio.Semaphore(self.size)
        # A stream may yield to application code. Never leave an acquisition timer
        # armed across that yield, or it could cancel an unrelated consumer await.
        async with asyncio.timeout(wait):
            await slots.acquire()
        try:
            yield
        finally:
            slots.release()
