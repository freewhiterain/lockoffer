"""Claim persisted jobs and publish business results in a single transaction."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models import AsyncJob, InterviewSession, LibraryDocument
from app.services.interview_engine import audio_review
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.rag import indexer

SessionFactory = async_sessionmaker[AsyncSession]
Progress = Callable[[int], Awaitable[None]]


def _target_id(job: AsyncJob, field: str) -> UUID | None:
    try:
        return UUID(str(job.payload.get(field, "")))
    except ValueError:
        return None


def _audio_target(job: AsyncJob):
    return (
        InterviewSession.id == _target_id(job, "session_id"),
        InterviewSession.user_id == job.user_id,
        InterviewSession.session_kind == "real_audio_review",
        InterviewSession.audio_file_url.is_not(None),
        InterviewSession.audio_file_url == job.payload.get("storage_key"),
    )


async def _run_job(db: AsyncSession, job: AsyncJob, progress: Progress) -> dict:
    if job.job_type == "memory_recompute":
        return await recompute_user_memory(db, user_id=job.user_id, progress_callback=progress)
    if job.job_type == "asr_transcribe":
        session_id = await db.scalar(
            select(InterviewSession.id).where(*_audio_target(job)).with_for_update()
        )
        if session_id is None:
            raise ValueError("audio review job does not match its owned session")
        return await audio_review.process_audio_review(
            db, session_id=session_id, user_id=job.user_id, progress_callback=progress
        )
    if job.job_type == "doc_index":
        document_id = _target_id(job, "document_id")
        if document_id is None:
            raise ValueError("invalid document id")
        count = await indexer.index_library_document(
            db, document_id=document_id, user_id=job.user_id, progress_callback=progress
        )
        return {"document_id": str(document_id), "chunk_count": count}
    raise ValueError("unsupported async job type")


async def _record_failure(db: AsyncSession, job_id: UUID, error: Exception) -> None:
    job = await db.scalar(select(AsyncJob).where(AsyncJob.id == job_id).with_for_update())
    if job is None or job.status != "running":
        return
    # Partial output was rolled back. Never delete existing turns or invalidate
    # a report/document another job already completed.
    if job.job_type == "asr_transcribe":
        await db.execute(
            update(InterviewSession)
            .where(*_audio_target(job), InterviewSession.status == "evaluating")
            .values(status="failed")
        )
        operation = "audio review"
    elif job.job_type == "doc_index":
        await db.execute(
            update(LibraryDocument)
            .where(
                LibraryDocument.id == _target_id(job, "document_id"),
                LibraryDocument.user_id == job.user_id,
                LibraryDocument.parse_status == "pending",
            )
            .values(parse_status="failed")
        )
        operation = "document indexing"
    else:
        operation = "memory recomputation"
    job.status = "failed"
    job.error_message = f"{type(error).__name__}: {operation} failed"
    await db.commit()


def _progress_reporter(factory: SessionFactory, job_id: UUID) -> Progress:
    last = 1

    async def report(value: int) -> None:
        nonlocal last
        value = min(99, value)
        if value <= last:
            return
        # Only publish the progress counter. A busy pool must not deadlock
        # workers that already hold one connection each for their results.
        async with factory.begin() as reporter:
            try:
                async with asyncio.timeout(0.5):
                    await reporter.connection()
            except (TimeoutError, PoolTimeout):
                last = 99
                return
            await reporter.execute(
                update(AsyncJob)
                .where(AsyncJob.id == job_id, AsyncJob.status == "running")
                .values(progress=value)
            )
        last = value

    return report


async def _owns_job(db: AsyncSession, job_id: UUID) -> bool:
    # Process death releases this lock along with all unpublished results.
    # A row lock here would block the independent progress reporter.
    key = func.hashtextextended(f"async-job:{job_id}", 0)
    return bool(await db.scalar(select(func.pg_try_advisory_xact_lock(key))))


async def execute_async_job(
    job_id: UUID,
    *,
    session_factory: SessionFactory = AsyncSessionLocal,
) -> None:
    async with session_factory() as db:
        claimed = await db.scalar(
            update(AsyncJob)
            .where(AsyncJob.id == job_id, AsyncJob.status == "pending")
            .values(status="running", progress=1)
            .returning(AsyncJob.id)
        )
        if claimed:
            await db.commit()
        if not await _owns_job(db, job_id):
            return
        # A recovery worker can win the race between claim and execution.
        # Re-read the state *after* acquiring the transaction lock.
        job = await db.get(AsyncJob, job_id)
        if job is None or job.status != "running":
            return

        try:
            job.result = await _run_job(db, job, _progress_reporter(session_factory, job_id))
            job.status = "succeeded" if job.job_type == "doc_index" else "completed"
            job.progress = 100
            job.error_message = None
            await db.commit()
        except Exception as error:
            await db.rollback()
            if await _owns_job(db, job_id):
                await _record_failure(db, job_id, error)
