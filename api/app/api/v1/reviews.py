from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import CurrentUser, Database
from app.core.jobs import execute_async_job
from app.core.responses import APIError, success_response
from app.models import Application, AsyncJob, InterviewSession, JobDescription, Resume
from app.providers.storage import StorageProvider, create_storage_provider
from app.schemas.reviews import AudioReviewUploadResponse
from app.services.interview_engine.audio_files import (
    MAX_AUDIO_BYTES,
    SUPPORTED_AUDIO_EXTENSIONS,
    valid_audio_signature,
)

logger = logging.getLogger(__name__)
router = APIRouter()
ReviewJobExecutor = Callable[[UUID], Awaitable[None]]


def get_review_storage() -> StorageProvider:
    return create_storage_provider()


def get_review_job_executor() -> ReviewJobExecutor:
    return execute_async_job


async def _review_resume(
    db: AsyncSession, user_id: UUID, application: Application | None, resume_id: UUID | None
) -> Resume | None:
    linked_id = application.resume_id if application else None
    selected_id = resume_id or linked_id
    if selected_id is None:
        return None
    resume = await db.scalar(
        select(Resume).where(Resume.id == selected_id, Resume.user_id == user_id)
    )
    # A stale application link may be absent, but an explicit selection must resolve.
    if resume_id is not None and resume is None:
        raise APIError(404, 40401, "关联的简历不存在")
    if linked_id is not None and linked_id != selected_id:
        raise APIError(404, 40401, "关联的投递记录不存在")
    return resume


async def _owned_binding(
    db: AsyncSession,
    *,
    user_id: UUID,
    application_id: UUID | None,
    job_id: UUID | None,
    resume_id: UUID | None,
) -> tuple[Application | None, JobDescription | None, Resume | None]:
    application = None
    if application_id is not None:
        application = await db.scalar(
            select(Application).where(
                Application.id == application_id,
                Application.user_id == user_id,
            )
        )
        if application is None:
            raise APIError(404, 40401, "关联的投递记录不存在")

    job = None
    selected_job_id = job_id or (application.job_id if application is not None else None)
    if selected_job_id is not None:
        job = await db.scalar(
            select(JobDescription).where(
                JobDescription.id == selected_job_id,
                JobDescription.user_id == user_id,
            )
        )
        if job is None:
            raise APIError(404, 40401, "关联的职位不存在")
        if application is not None and application.job_id != job.id:
            raise APIError(404, 40401, "关联的投递记录不存在")

    resume = await _review_resume(db, user_id, application, resume_id)
    return application, job, resume


async def _discard_recording(storage: StorageProvider, key: str) -> None:
    try:
        await storage.delete(key)
    except Exception:
        logger.exception("Could not clean up an uncommitted recording: %s", key)


@router.post("/upload-audio", status_code=201)
async def upload_audio_review(
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser,
    db: Database,
    file: Annotated[UploadFile, File()],
    storage: Annotated[StorageProvider, Depends(get_review_storage)],
    job_executor: Annotated[ReviewJobExecutor, Depends(get_review_job_executor)],
    application_id: Annotated[UUID | None, Form()] = None,
    job_id: Annotated[UUID | None, Form()] = None,
    resume_id: Annotated[UUID | None, Form()] = None,
) -> dict:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", maxsplit=1)[-1].strip()
    if not filename:
        raise APIError(400, 40001, "请提供有效的音频文件名")
    extension = PurePosixPath(filename).suffix.lower()
    if extension not in SUPPORTED_AUDIO_EXTENSIONS:
        raise APIError(415, 41501, "仅支持 MP3、M4A、WAV、OGG 或 WEBM 音频")

    content = await file.read(MAX_AUDIO_BYTES + 1)
    if len(content) > MAX_AUDIO_BYTES:
        raise APIError(413, 41301, "录音文件不能超过 150 MiB")
    if not content:
        raise APIError(422, 42201, "音频文件为空，请选择有效录音")
    if not valid_audio_signature(extension, content):
        raise APIError(415, 41501, "音频格式与文件扩展名不匹配")

    application, job, resume = await _owned_binding(
        db,
        user_id=user.id,
        application_id=application_id,
        job_id=job_id,
        resume_id=resume_id,
    )
    session_id = uuid4()
    storage_key = f"users/{user.id}/interviews/{session_id}{extension}"

    session = InterviewSession(
        id=session_id,
        user_id=user.id,
        session_kind="real_audio_review",
        application_id=application.id if application else None,
        job_id=job.id if job else None,
        resume_id=resume.id if resume else None,
        interview_type="real_audio",
        audio_file_url=storage_key,
        status="evaluating",
    )
    # Reserve the job ID locally. No readback may invalidate a committed upload.
    async_job_id = uuid4()
    async_job = AsyncJob(
        id=async_job_id,
        user_id=user.id,
        job_type="asr_transcribe",
        status="pending",
        progress=0,
        payload={"session_id": str(session_id), "storage_key": storage_key},
    )
    try:
        await storage.put(storage_key, content, file.content_type or "application/octet-stream")
    except Exception as exc:
        # A failed write may have already created a partial file at this unique key.
        await _discard_recording(storage, storage_key)
        raise APIError(503, 50301, "录音存储暂不可用，请稍后重试") from exc

    try:
        db.add_all([session, async_job])
        await db.commit()
    except Exception:
        try:
            await db.rollback()
        finally:
            await _discard_recording(storage, storage_key)
        raise

    background_tasks.add_task(job_executor, async_job_id)
    data = AudioReviewUploadResponse(session_id=session_id, job_id=async_job_id)
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)
