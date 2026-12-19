"""Serialize short writes to a practice turn without holding locks during inference."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import InterviewSession, InterviewTurn

# Allow the 12s model deadline plus time to return a connection and commit.
_LEASE_DURATION = timedelta(seconds=30)


async def get_owned_session(
    db: AsyncSession, *, session_id: UUID, user_id: UUID, lock: bool = False
) -> InterviewSession:
    statement = select(InterviewSession).where(
        InterviewSession.id == session_id,
        InterviewSession.user_id == user_id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    session = await db.scalar(statement)
    if session is None:
        raise APIError(404, 40401, "模拟面试场次不存在")
    return session


async def load_session_turns(db: AsyncSession, session_id: UUID) -> list[InterviewTurn]:
    statement = (
        select(InterviewTurn)
        .where(InterviewTurn.session_id == session_id)
        .order_by(InterviewTurn.turn_index)
        .execution_options(populate_existing=True)
    )
    return list(await db.scalars(statement))


async def lock_step(
    db: AsyncSession, *, session_id: UUID, turn_id: UUID, user_id: UUID, expected: int | None
) -> tuple[InterviewSession, InterviewTurn]:
    session = await get_owned_session(db, session_id=session_id, user_id=user_id, lock=True)
    if session.status != "active" or not session.is_mock:
        raise APIError(409, 40901, "本场模拟面试已结束")
    turn = await db.scalar(
        select(InterviewTurn)
        .where(InterviewTurn.id == turn_id, InterviewTurn.session_id == session.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if turn is None:
        raise APIError(404, 40401, "面试题目不存在")
    current = await db.scalar(
        select(InterviewTurn.id)
        .where(InterviewTurn.session_id == session.id, InterviewTurn.evaluation_json.is_(None))
        .order_by(InterviewTurn.turn_index)
        .limit(1)
    )
    if current != turn.id:
        raise APIError(409, 40901, "请按顺序回答当前题目")
    if expected is not None and expected != len(turn.followups_json or []):
        raise APIError(409, 40901, "题目已更新，请查看最新追问再回答")
    return session, turn


def _clear(turn: InterviewTurn) -> None:
    turn.evaluation_id = None
    turn.evaluation_expires_at = None


async def require_idle(db: AsyncSession, turn: InterviewTurn) -> None:
    """Called under the session lock by answer, skip and finish."""
    if turn.evaluation_id is None:
        return
    now = await db.scalar(select(func.clock_timestamp()))
    if turn.evaluation_expires_at and turn.evaluation_expires_at > now:
        raise APIError(409, 40901, "本题正在评分，请稍后刷新进度")
    _clear(turn)


@dataclass(frozen=True)
class EvaluationLease:
    session_id: UUID
    turn_id: UUID
    user_id: UUID
    step: int
    token: UUID

    @classmethod
    async def reserve(cls, db: AsyncSession, turn: InterviewTurn, user_id: UUID) -> EvaluationLease:
        """Publish only the owner and expiry. The draft stays in request memory."""
        lease = cls(turn.session_id, turn.id, user_id, len(turn.followups_json or []), uuid4())
        now = await db.scalar(select(func.clock_timestamp()))
        turn.evaluation_id = lease.token
        turn.evaluation_expires_at = now + _LEASE_DURATION
        await db.commit()
        return lease

    async def reclaim(self, db: AsyncSession) -> tuple[InterviewSession, InterviewTurn]:
        session, turn = await lock_step(
            db,
            session_id=self.session_id,
            turn_id=self.turn_id,
            user_id=self.user_id,
            expected=self.step,
        )
        self.claim_locked(turn)
        return session, turn

    def claim_locked(self, turn: InterviewTurn) -> None:
        """The caller has re-locked the appropriate active or completed turn."""
        if (
            turn.id != self.turn_id
            or turn.session_id != self.session_id
            or turn.evaluation_id != self.token
            or len(turn.followups_json or []) != self.step
        ):
            raise APIError(409, 40901, "本次评分已被替换，请刷新进度")
        _clear(turn)

    async def release(self, db: AsyncSession) -> None:
        """A cancelled worker must never clear a newer worker's lease."""
        await db.rollback()
        await db.execute(
            update(InterviewTurn)
            .where(InterviewTurn.id == self.turn_id, InterviewTurn.evaluation_id == self.token)
            .values(evaluation_id=None, evaluation_expires_at=None)
        )
        await db.commit()
