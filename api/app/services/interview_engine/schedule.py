from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSchedule
from app.services.application_board import upcoming_interviews


def next_interview_at(*, user_id: UUID, application_id: UUID, now: datetime):
    return (
        upcoming_interviews(user_id=user_id, now=now)
        .with_only_columns(func.min(InterviewSchedule.start_at))
        .where(InterviewSchedule.application_id == application_id)
        .correlate(None)
    )


async def time_until_interview(
    db: AsyncSession, *, user_id: UUID, application_id: UUID, now: datetime
) -> timedelta | None:
    next_interview = await db.scalar(
        next_interview_at(user_id=user_id, application_id=application_id, now=now)
    )
    return next_interview - now if next_interview is not None else None
