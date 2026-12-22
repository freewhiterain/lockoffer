"""Resume unfinished jobs after startup without delaying HTTP readiness."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import literal, select

from app.core.database import AsyncSessionLocal
from app.core.jobs import JOB_CONCURRENCY, SessionFactory, execute_async_job
from app.models import AsyncJob

logger = logging.getLogger(__name__)


async def _unfinished(session_factory: SessionFactory) -> AsyncIterator[UUID]:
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
            yield job_id
        cursor = ids[-1]


async def _recover_one(job_id: UUID, factory: SessionFactory) -> None:
    try:
        await execute_async_job(job_id, session_factory=factory)
    except Exception as error:
        # A single connection failure must not cancel paid work in sibling tasks.
        logger.warning("Background job interrupted (%s)", type(error).__name__)


async def recover_jobs(session_factory: SessionFactory = AsyncSessionLocal) -> None:
    # Bound task creation as well as DB access. A slow recording must not
    # hold up the next page of pending uploads and memory updates.
    pending: set[asyncio.Task[None]] = set()
    async with asyncio.TaskGroup() as group:
        async for job_id in _unfinished(session_factory):
            if len(pending) >= JOB_CONCURRENCY:
                _, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            pending.add(group.create_task(_recover_one(job_id, session_factory)))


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
