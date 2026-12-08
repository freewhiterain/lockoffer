from uuid import UUID

from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jobs import execute_async_job
from app.models import AsyncJob


async def request_memory_recalculation(
    db: AsyncSession,
    user_id: UUID,
    *,
    background_tasks: BackgroundTasks,
) -> AsyncJob:
    """Persist a memory job and dispatch it after the API response is sent."""
    job = AsyncJob(
        user_id=user_id,
        job_type="memory_recompute",
        status="pending",
        progress=0,
        payload={},
    )
    db.add(job)
    await db.flush()
    background_tasks.add_task(execute_async_job, job.id)
    return job
