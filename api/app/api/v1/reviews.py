from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import CurrentUser, Database
from app.core.jobs import execute_async_job
from app.core.responses import APIError, success_response
from app.models import Application, AsyncJob, InterviewSession, JobDescription, Resume
from app.providers.storage import StorageProvider, create_storage_provider
from app.schemas.reviews import AudioReviewUploadResponse, TranscriptConfirmation
from app.services.interview_engine.audio_files import (
    AUDIO_TYPES,
    MAX_AUDIO_BYTES,
    SUPPORTED_AUDIO_EXTENSIONS,
    read_audio,
    valid_audio_signature,
)
from app.services.interview_engine.transcript import Recording, assemble_confirmed
from app.services.interview_engine.turn_progress import get_owned_session
from app.services.uploads import commit_upload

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
    async_job = AsyncJob(
        user_id=user.id,
        job_type="asr_transcribe",
        status="pending",
        progress=0,
        payload={"session_id": str(session_id), "storage_key": storage_key},
    )
    await commit_upload(
        db,
        storage,
        key=storage_key,
        content=content,
        content_type=file.content_type,
        records=(session, async_job),
        storage_error="录音存储暂不可用，请稍后重试",
    )

    background_tasks.add_task(job_executor, async_job.id)
    data = AudioReviewUploadResponse(session_id=session_id, job_id=async_job.id)
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)


async def _pending_recording(
    db: AsyncSession, user_id: UUID, session_id: UUID, *, confirmation_id: UUID | None = None
) -> tuple[InterviewSession, AsyncJob, Recording]:
    # A competing confirmation waits here and observes the new session status.
    session = await get_owned_session(
        db, session_id=session_id, user_id=user_id, lock=confirmation_id is not None
    )
    if session.session_kind != "real_audio_review" or not session.audio_file_url:
        raise APIError(404, 40401, "录音复盘不存在")
    conflict = APIError(409, 40901, "当前录音没有待核对的转写，请刷新复盘列表")
    if session.status != "failed" or not (session.blueprint_json or {}).get("needs_confirmation"):
        raise conflict
    job = await db.scalar(
        select(AsyncJob)
        .where(
            AsyncJob.user_id == user_id,
            AsyncJob.job_type == "asr_transcribe",
            AsyncJob.status == "failed",
            AsyncJob.payload["session_id"].as_string() == str(session.id),
            AsyncJob.payload["storage_key"].as_string() == session.audio_file_url,
            AsyncJob.result["needs_confirmation"].as_boolean().is_(True),
        )
        .order_by(AsyncJob.created_at.desc(), AsyncJob.id.desc())
        .limit(1)
    )
    if (
        not job
        or "recording" not in job.payload
        or (confirmation_id is not None and job.id != confirmation_id)
    ):
        raise conflict
    return session, job, Recording.model_validate(job.payload["recording"])


@router.get("/{session_id}/recording", response_class=Response)
async def play_review_recording(
    session_id: UUID,
    user: CurrentUser,
    db: Database,
    storage: Annotated[StorageProvider, Depends(get_review_storage)],
) -> Response:
    """Only the owner can listen to an unresolved review. No public audio URL."""
    session, _, _ = await _pending_recording(db, user.id, session_id)
    key = session.audio_file_url or ""
    if PurePosixPath(key).with_suffix("").as_posix() != f"users/{user.id}/interviews/{session_id}":
        raise APIError(404, 40401, "找不到这份录音")
    try:
        extension, audio = await read_audio(storage, key)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        raise APIError(404, 40401, "原录音不可用，仍可核对转写") from exc
    except Exception as exc:
        raise APIError(503, 50301, "暂时无法读取录音，请稍后重试") from exc
    return Response(
        content=audio,
        media_type=AUDIO_TYPES[extension],
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/{session_id}/transcript")
async def get_review_transcript(
    session_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    db: Database,
) -> dict:
    _, job, recording = await _pending_recording(db, user.id, session_id)
    response.headers["Cache-Control"] = "private, no-store"
    data = {
        "session_id": str(session_id),
        "job_id": str(job.id),
        "reason": job.result["reason"],
        "segments": [
            {"id": i, **segment.model_dump(mode="json")}
            for i, segment in enumerate(recording.segments, 1)
        ],
    }
    return success_response(data, request_id=request.state.request_id)


@router.post("/{session_id}/confirm-transcript", status_code=202)
async def confirm_review_transcript(
    session_id: UUID,
    body: TranscriptConfirmation,
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser,
    db: Database,
    job_executor: Annotated[ReviewJobExecutor, Depends(get_review_job_executor)],
) -> dict:
    session, previous, recording = await _pending_recording(
        db, user.id, session_id, confirmation_id=body.job_id
    )
    try:
        assemble_confirmed(recording.segments, body.assignments)
    except ValueError as exc:
        raise APIError(422, 42201, str(exc)) from exc

    recording.confirmed = body.assignments
    previous.payload = {k: v for k, v in previous.payload.items() if k != "recording"}
    previous.result = {"session_id": str(session_id), "needs_confirmation": False}
    session.blueprint_json = {
        k: v for k, v in session.blueprint_json.items() if k != "needs_confirmation"
    }
    session.status = "evaluating"
    job = AsyncJob(
        user_id=user.id,
        job_type="asr_transcribe",
        status="pending",
        progress=0,
        payload={**previous.payload, "recording": recording.model_dump(mode="json")},
    )
    db.add(job)
    await db.flush()
    data = AudioReviewUploadResponse(session_id=session_id, job_id=job.id)
    await db.commit()
    background_tasks.add_task(job_executor, data.job_id)
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)
