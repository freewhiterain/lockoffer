from __future__ import annotations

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

router = APIRouter()
MAX_AUDIO_BYTES = 150 * 1024 * 1024
SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".ogg", ".webm"}
ReviewJobExecutor = Callable[[UUID], Awaitable[None]]


def get_review_storage() -> StorageProvider:
    return create_storage_provider()


def get_review_job_executor() -> ReviewJobExecutor:
    return execute_async_job


def _valid_audio_signature(extension: str, content: bytes) -> bool:
    if extension == ".mp3":
        return content.startswith(b"ID3") or (
            len(content) >= 2 and content[0] == 0xFF and content[1] & 0xE0 == 0xE0
        )
    if extension == ".m4a":
        return len(content) >= 12 and content[4:8] == b"ftyp"
    if extension == ".wav":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WAVE"
    if extension == ".ogg":
        return content.startswith(b"OggS")
    if extension == ".webm":
        return content.startswith(b"\x1a\x45\xdf\xa3")
    return False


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

    resume = None
    if resume_id is not None:
        resume = await db.scalar(
            select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
        )
        if resume is None:
            raise APIError(404, 40401, "关联的简历不存在")

    if application is not None and application.resume_id is not None:
        if resume is not None and application.resume_id != resume.id:
            raise APIError(404, 40401, "关联的投递记录不存在")
        if resume is None:
            resume = await db.scalar(
                select(Resume).where(
                    Resume.id == application.resume_id,
                    Resume.user_id == user_id,
                )
            )

    return application, job, resume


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
    if not _valid_audio_signature(extension, content):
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
    await storage.put(storage_key, content, file.content_type or "application/octet-stream")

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
    async_job = AsyncJob(
        user_id=user.id,
        job_type="asr_transcribe",
        status="pending",
        progress=0,
        payload={"session_id": str(session_id), "storage_key": storage_key},
    )
    db.add_all([session, async_job])
    try:
        await db.commit()
        await db.refresh(async_job)
    except Exception:
        await db.rollback()
        await storage.delete(storage_key)
        raise

    background_tasks.add_task(job_executor, async_job.id)
    data = AudioReviewUploadResponse(
        session_id=session_id,
        job_id=async_job.id,
    )
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)
