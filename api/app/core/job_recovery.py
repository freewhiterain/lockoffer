"""Resume unfinished jobs after startup without delaying HTTP readiness."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from sqlalchemy import literal, select

from app.core.database import AsyncSessionLocal
from app.core.jobs import SessionFactory, execute_async_job
from app.models import AsyncJob

logger = logging.getLogger(__name__)


async def recover_jobs(session_factory: SessionFactory = AsyncSessionLocal) -> None:
    cursor = None
    while True:
        query = (
            select(AsyncJob.id)
            .where(
                # PostgreSQL must see the partial index predicate even for generic plans.
                AsyncJob.status.in_(
                    [literal(value, literal_execute=True) for value in ("pending", "running")]
                ),
                AsyncJob.job_type.in_(("memory_recompute", "asr_transcribe", "doc_index")),
            )
            .order_by(AsyncJob.id)
            .limit(64)
        )
        if cursor is not None:
            query = query.where(AsyncJob.id > cursor)
        async with session_factory() as db:
            ids = (await db.scalars(query)).all()
        if not ids:
            return
        for job_id in ids:
            await execute_async_job(job_id, session_factory=session_factory)
        cursor = ids[-1]


async def _watch_jobs() -> None:
    while True:
        try:
            await recover_jobs()
        except Exception as error:
            logger.warning("Background recovery interrupted (%s)", type(error).__name__)
        # Also handle workers lost during rolling restarts or transient DB outages.
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker = asyncio.create_task(_watch_jobs(), name="job-recovery")
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
