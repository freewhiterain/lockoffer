from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models import AsyncJob
from app.services.memory_engine.recompute import recompute_user_memory

SessionFactory = async_sessionmaker[AsyncSession]


async def execute_async_job(
    job_id: UUID,
    *,
    session_factory: SessionFactory = AsyncSessionLocal,
) -> None:
    """Claim and execute a persisted background job, recording progress/errors."""
    async with session_factory() as db:
        job = await db.scalar(
            select(AsyncJob).where(AsyncJob.id == job_id).with_for_update()
        )
        if job is None or job.status != "pending":
            return

        job.status = "running"
        job.progress = 1
        await db.commit()

        try:
            if job.job_type != "memory_recompute":
                raise ValueError("unsupported async job type")

            async def record_progress(progress: int) -> None:
                job.progress = max(job.progress, min(99, max(1, progress)))
                await db.commit()

            result = await recompute_user_memory(
                db,
                user_id=job.user_id,
                progress_callback=record_progress,
            )
            job.status = "completed"
            job.progress = 100
            job.result = result
            job.error_message = None
            await db.commit()
        except Exception as error:
            await db.rollback()
            failed_job = await db.scalar(
                select(AsyncJob).where(AsyncJob.id == job_id).with_for_update()
            )
            if failed_job is None:
                return
            failed_job.status = "failed"
            failed_job.progress = max(1, failed_job.progress)
            failed_job.error_message = (
                f"{type(error).__name__}: memory recomputation failed"
            )
            await db.commit()
