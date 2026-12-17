from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSchedule


async def time_until_interview(
    db: AsyncSession, *, user_id: UUID, application_id: UUID, now: datetime
) -> timedelta | None:
    next_interview = await db.scalar(
        select(InterviewSchedule.start_at)
        .where(
            InterviewSchedule.user_id == user_id,
            InterviewSchedule.application_id == application_id,
            InterviewSchedule.status == "upcoming",
            InterviewSchedule.event_type == "interview",
            InterviewSchedule.start_at >= now,
        )
        .order_by(InterviewSchedule.start_at)
        .limit(1)
    )
    return next_interview - now if next_interview is not None else None
