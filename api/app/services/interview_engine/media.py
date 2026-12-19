"""Admission and read-only prompt snapshots for paid, short-lived media tasks."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import contextmanager
from time import monotonic
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.responses import APIError
from app.models import User
from app.providers.speech import resolve_user_speech_config
from app.services.interview_engine.dialogue import conversation_prompt
from app.services.interview_engine.turn_progress import load_session_turns, lock_step, require_idle

Channel = Literal["qwen_dictation", "qwen_read_aloud"]


async def current_prompt(
    db: AsyncSession,
    user: User,
    session_id: UUID,
    turn_id: UUID,
    step: int,
    channel: Channel,
) -> str:
    """Use the same turn ordering as submission. Release the transaction before any audio."""
    try:
        if (
            not get_settings().qwen_available(user.id)
            or not resolve_user_speech_config(user)[channel]
        ):
            raise APIError(403, 40301, "尚未启用这项千问语音服务，请检查语音设置")
        _, turn = await lock_step(
            db, session_id=session_id, user_id=user.id, turn_id=turn_id, expected=step
        )
        await require_idle(db, turn)
        if step:
            return turn.followups_json[-1]["question"]
        if channel == "qwen_dictation":
            return turn.question_text
        return conversation_prompt(turn, await load_session_turns(db, session_id))
    finally:
        await db.rollback()


class MediaSlots:
    """Per-worker guard for the finite set of accounts allowed to use server audio."""

    def __init__(self) -> None:
        self.active: set[tuple[UUID, Channel]] = set()
        self.starts: dict[UUID, deque[float]] = defaultdict(deque)

    @contextmanager
    def acquire(self, user_id: UUID, channel: Channel) -> Iterator[None]:
        key = (user_id, channel)
        now = monotonic()
        recent = self.starts[user_id]
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if key in self.active or len(self.active) >= 16 or len(recent) >= 20:
            raise APIError(429, 42901, "语音请求过于频繁，请稍后再试")
        self.active.add(key)
        recent.append(now)
        try:
            yield
        finally:
            self.active.remove(key)
