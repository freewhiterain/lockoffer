from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models import AsyncJob, InterviewSession, InterviewTurn, LibraryDocument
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
            async def record_progress(progress: int) -> None:
                job.progress = max(job.progress, min(99, max(1, progress)))
                await db.commit()

            if job.job_type == "memory_recompute":
                result = await recompute_user_memory(
                    db,
                    user_id=job.user_id,
                    progress_callback=record_progress,
                )
                job.status = "completed"
                job.result = result
            elif job.job_type == "asr_transcribe":
                try:
                    session_id = UUID(str(job.payload.get("session_id", "")))
                except ValueError as error:
                    raise ValueError("audio review job has invalid session id") from error
                session = await db.scalar(
                    select(InterviewSession).where(
                        InterviewSession.id == session_id,
                        InterviewSession.user_id == job.user_id,
                        InterviewSession.session_kind == "real_audio_review",
                    )
                )
                if (
                    session is None
                    or not session.audio_file_url
                    or job.payload.get("storage_key") != session.audio_file_url
                ):
                    raise ValueError("audio review job does not match its owned session")
                from app.services.interview_engine.audio_review import process_audio_review

                job.result = await process_audio_review(
                    db,
                    session_id=session.id,
                    user_id=job.user_id,
                    progress_callback=record_progress,
                )
                job.status = "completed"
            elif job.job_type == "doc_index":
                document_id = UUID(str(job.payload.get("document_id", "")))
                from app.services.rag.indexer import index_library_document

                chunk_count = await index_library_document(
                    db,
                    document_id=document_id,
                    user_id=job.user_id,
                    progress_callback=record_progress,
                )
                job.status = "succeeded"
                job.result = {
                    "document_id": str(document_id),
                    "chunk_count": chunk_count,
                }
            else:
                raise ValueError("unsupported async job type")

            job.progress = 100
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
            if failed_job.job_type == "doc_index":
                try:
                    document_id = UUID(str(failed_job.payload.get("document_id", "")))
                except ValueError:
                    document_id = None
                if document_id is not None:
                    document = await db.scalar(
                        select(LibraryDocument).where(
                            LibraryDocument.id == document_id,
                            LibraryDocument.user_id == failed_job.user_id,
                        )
                    )
                    if document is not None:
                        document.parse_status = "failed"
                failed_job.error_message = f"{type(error).__name__}: document indexing failed"
            elif failed_job.job_type == "asr_transcribe":
                try:
                    session_id = UUID(str(failed_job.payload.get("session_id", "")))
                except ValueError:
                    session_id = None
                if session_id is not None:
                    session = await db.scalar(
                        select(InterviewSession).where(
                            InterviewSession.id == session_id,
                            InterviewSession.user_id == failed_job.user_id,
                        )
                    )
                    if session is not None:
                        session.status = "failed"
                        await db.execute(
                            delete(InterviewTurn).where(
                                InterviewTurn.session_id == session.id
                            )
                        )
                failed_job.error_message = f"{type(error).__name__}: audio review failed"
            else:
                failed_job.error_message = (
                    f"{type(error).__name__}: memory recomputation failed"
                )
            await db.commit()
