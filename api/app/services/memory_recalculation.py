from uuid import UUID

from fastapi import BackgroundTasks
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jobs import execute_async_job
from app.models import AsyncJob


async def request_memory_recalculation(
    db: AsyncSession,
    user_id: UUID,
    *,
    background_tasks: BackgroundTasks | None = None,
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
    if background_tasks is None:
        # Keep older internal callers compatible while they are upgraded to
        # pass FastAPI's post-response task collection.
        await db.execute(select(func.pg_notify("lockoffer_memory_recalculate", str(user_id))))
    else:
        background_tasks.add_task(execute_async_job, job.id)
    return job
