"""Claim persisted jobs and publish business results in a single transaction."""

from __future__ import annotations

import asyncio
from uuid import UUID
from weakref import WeakValueDictionary

from sqlalchemy import func, select, update
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models import AsyncJob, InterviewSession, LibraryDocument
from app.services.interview_engine import audio_review
from app.services.interview_engine.transcript import NeedsConfirmation, Recording
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.rag import indexer

SessionFactory = async_sessionmaker[AsyncSession]

# Reserve connections for HTTP traffic and the independent progress reporter.
# A Uvicorn worker runs one loop. Do not bind subsequent loops to the first one.
JOB_CONCURRENCY = 4
_limits: WeakValueDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakValueDictionary()


def _job_slots() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if (limit := _limits.get(loop)) is None:
        limit = _limits[loop] = asyncio.Semaphore(JOB_CONCURRENCY)
    return limit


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


async def _run_job(db: AsyncSession, job: AsyncJob, progress: _JobProgress) -> dict:
    if job.job_type == "memory_recompute":
        return await recompute_user_memory(db, user_id=job.user_id, progress_callback=progress)
    if job.job_type == "asr_transcribe":
        session_id = await db.scalar(
            select(InterviewSession.id).where(*_audio_target(job)).with_for_update()
        )
        if session_id is None:
            raise ValueError("audio review job does not match its owned session")
        saved = job.payload.get("recording")
        result = await audio_review.process_audio_review(
            db,
            session_id=session_id,
            user_id=job.user_id,
            progress_callback=progress,
            recording=Recording.model_validate(saved) if saved is not None else None,
            checkpoint=progress.checkpoint,
        )
        # The reporter wrote independently. Only discard the private copy when
        # the report and its evidence also commit.
        await db.execute(
            update(AsyncJob)
            .where(AsyncJob.id == job.id)
            .values(payload=AsyncJob.payload.delete_path(["recording"]))
        )
        return result
    if job.job_type == "doc_index":
        document_id = _target_id(job, "document_id")
        if document_id is None:
            raise ValueError("invalid document id")
        count = await indexer.index_library_document(
            db, document_id=document_id, user_id=job.user_id, progress_callback=progress
        )
        return {"document_id": str(document_id), "chunk_count": count}
    raise ValueError("unsupported async job type")


async def _record_failure(
    db: AsyncSession, job_id: UUID, error: Exception, recording: Recording | None
) -> None:
    job = await db.scalar(
        select(AsyncJob)
        .where(AsyncJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None or job.status != "running":
        return
    # Partial output was rolled back. Never delete existing turns or invalidate
    # a report/document another job already completed.
    if job.job_type == "asr_transcribe":
        target = await db.scalar(
            select(InterviewSession)
            .where(*_audio_target(job), InterviewSession.status == "evaluating")
            .with_for_update()
        )
        if target is not None:
            target.status = "failed"
        if (
            target is not None
            and isinstance(error, NeedsConfirmation)
            and (recording is not None or "recording" in job.payload)
        ):
            job.progress = max(job.progress, 45)
            if recording is not None and "recording" not in job.payload:
                job.payload = {**job.payload, "recording": recording.model_dump(mode="json")}
            target.blueprint_json = {**(target.blueprint_json or {}), "needs_confirmation": True}
            job.result = {
                "session_id": str(target.id),
                "needs_confirmation": True,
                "reason": error.reason,
            }
            job.status = "failed"
            job.error_message = str(error)
            await db.commit()
            return
        job.payload = {k: v for k, v in job.payload.items() if k != "recording"}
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


class _JobProgress:
    """Publish a private ASR checkpoint without committing partial business results."""

    def __init__(self, factory: SessionFactory, job: AsyncJob):
        self.factory = factory
        self.job_id = job.id
        self.last = job.progress
        self.recording: Recording | None = None

    async def checkpoint(self, recording: Recording) -> None:
        self.recording = recording
        await self._publish(
            payload=AsyncJob.payload.concat({"recording": recording.model_dump(mode="json")})
        )

    async def __call__(self, value: int) -> None:
        value = min(99, value)
        if value > self.last:
            self.last = value if await self._publish(progress=value) else 99

    async def _publish(self, **values) -> bool:
        # A busy pool must not deadlock workers holding a connection each.
        # On contention, keep the transcript in memory for the failure handler.
        async with self.factory.begin() as reporter:
            try:
                async with asyncio.timeout(0.5):
                    await reporter.connection()
            except (TimeoutError, PoolTimeout):
                return False
            await reporter.execute(
                update(AsyncJob)
                .where(AsyncJob.id == self.job_id, AsyncJob.status == "running")
                .values(**values)
            )
        return True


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
    async with _job_slots(), session_factory() as db:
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

        progress = _JobProgress(session_factory, job)
        try:
            # An ordinary business error must not release ownership between
            # rolling back partial writes and recording failure.
            async with db.begin_nested():
                job.result = await _run_job(db, job, progress)
                job.status = "succeeded" if job.job_type == "doc_index" else "completed"
                job.progress = 100
                job.error_message = None
            await db.commit()
        except Exception as error:
            if not db.is_active:
                await db.rollback()
                if not await _owns_job(db, job_id):
                    return
            await _record_failure(db, job_id, error, progress.recording)
