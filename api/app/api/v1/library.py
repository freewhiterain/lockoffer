from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import PurePosixPath
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import CurrentUser, Database
from app.core.jobs import execute_async_job
from app.core.responses import APIError, success_response
from app.models import AsyncJob, LibraryChunk, LibraryDocument, MemorySource
from app.providers.storage import StorageProvider, create_storage_provider
from app.schemas.library import (
    LibraryDocumentListResponse,
    LibraryDocumentPreviewResponse,
    LibraryDocumentResponse,
    LibraryDocumentUploadResponse,
    LibraryParseStatus,
)
from app.services.memory_recalculation import request_memory_recalculation
from app.services.rag.chunker import MAX_DOCUMENT_BYTES, SUPPORTED_EXTENSIONS

router = APIRouter()
LibraryJobExecutor = Callable[[UUID], Awaitable[None]]
LibraryFolder = Literal["jd", "project", "notes", "interview_exp", "audio"]


def get_library_storage() -> StorageProvider:
    return create_storage_provider()


def get_library_job_executor() -> LibraryJobExecutor:
    return execute_async_job


def _document_data(document: LibraryDocument) -> dict:
    return LibraryDocumentResponse.model_validate(document).model_dump(mode="json")


async def _owned_document(
    db: AsyncSession,
    *,
    document_id: UUID,
    user_id: UUID,
) -> LibraryDocument:
    document = await db.scalar(
        select(LibraryDocument).where(
            LibraryDocument.id == document_id,
            LibraryDocument.user_id == user_id,
        )
    )
    if document is None:
        raise APIError(404, 40401, "资料不存在")
    return document


@router.get("/documents")
async def list_library_documents(
    request: Request,
    user: CurrentUser,
    db: Database,
    folder: LibraryFolder | None = None,
    q: str | None = None,
    parse_status: LibraryParseStatus | None = None,
    scope: Literal["private", "system", "all"] = "private",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    if page < 1 or not 1 <= page_size <= 100:
        raise APIError(400, 40001, "分页参数无效")
    if scope == "system":
        filters = [LibraryDocument.visibility == "system"]
    elif scope == "all":
        filters = [
            or_(
                LibraryDocument.user_id == user.id,
                LibraryDocument.visibility == "system",
            )
        ]
    else:
        filters = [LibraryDocument.user_id == user.id]
    if parse_status is not None:
        filters.append(LibraryDocument.parse_status == parse_status)
    if q and q.strip():
        term = f"%{q.strip()}%"
        filters.append(LibraryDocument.title.ilike(term))

    folder_counts = {
        str(folder_name): int(count)
        for folder_name, count in (
            await db.execute(
                select(LibraryDocument.folder, func.count(LibraryDocument.id))
                .where(*filters)
                .group_by(LibraryDocument.folder)
            )
        ).all()
    }
    document_filters = [*filters]
    if folder is not None:
        document_filters.append(LibraryDocument.folder == folder)

    total = int(
        await db.scalar(select(func.count(LibraryDocument.id)).where(*document_filters)) or 0
    )
    documents = list(
        (
            await db.scalars(
                select(LibraryDocument)
                .where(*document_filters)
                .order_by(LibraryDocument.created_at.desc(), LibraryDocument.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    data = LibraryDocumentListResponse(
        items=[LibraryDocumentResponse.model_validate(document) for document in documents],
        total=total,
        page=page,
        page_size=page_size,
        folder_counts=folder_counts,
    )
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)


@router.post("/documents", status_code=201)
async def upload_library_document(
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser,
    db: Database,
    file: Annotated[UploadFile, File()],
    storage: Annotated[StorageProvider, Depends(get_library_storage)],
    job_executor: Annotated[LibraryJobExecutor, Depends(get_library_job_executor)],
    folder: Annotated[LibraryFolder, Form()] = "notes",
) -> dict:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", maxsplit=1)[-1].strip()
    extension = PurePosixPath(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise APIError(415, 41501, "仅支持 PDF、DOCX、Markdown 或 TXT 文件")
    if not filename:
        raise APIError(400, 40001, "请提供有效的文件名")
    content = await file.read(MAX_DOCUMENT_BYTES + 1)
    if len(content) > MAX_DOCUMENT_BYTES:
        raise APIError(413, 41301, "资料文件不能超过 20 MiB")
    if not content or not content.strip():
        raise APIError(422, 42201, "资料文件为空，请选择包含文字的文件")

    document_id = uuid4()
    storage_key = f"users/{user.id}/library/{document_id}{extension}"
    await storage.put(storage_key, content, file.content_type or "application/octet-stream")
    document = LibraryDocument(
        id=document_id,
        user_id=user.id,
        folder=folder,
        title=filename[:255],
        file_type=extension[1:],
        file_url=storage_key,
        file_size_bytes=len(content),
        parse_status="pending",
        chunk_count=0,
    )
    job = AsyncJob(
        user_id=user.id,
        job_type="doc_index",
        status="pending",
        progress=0,
        payload={"document_id": str(document_id)},
    )
    db.add_all([document, job])
    try:
        await db.commit()
        await db.refresh(document)
        await db.refresh(job)
    except Exception:
        await db.rollback()
        await storage.delete(storage_key)
        raise

    background_tasks.add_task(job_executor, job.id)
    data = LibraryDocumentUploadResponse(
        document=LibraryDocumentResponse.model_validate(document),
        job_id=job.id,
    )
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)


@router.get("/documents/{document_id}/preview")
async def preview_library_document(
    document_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict:
    document = await db.scalar(
        select(LibraryDocument).where(
            LibraryDocument.id == document_id,
            or_(
                LibraryDocument.user_id == user.id,
                LibraryDocument.visibility == "system",
            ),
        )
    )
    if document is None:
        raise APIError(404, 40401, "璧勬枡涓嶅瓨鍦?")
    chunks = list(
        (
            await db.scalars(
                select(LibraryChunk)
                .where(
                    LibraryChunk.document_id == document.id,
                    or_(
                        LibraryChunk.user_id == user.id,
                        LibraryChunk.visibility == "system",
                    ),
                )
                .order_by(LibraryChunk.chunk_index)
            )
        ).all()
    )
    content_parts: list[str] = []
    last_heading: str | None = None
    for chunk in chunks:
        chunk_content = chunk.content
        if content_parts:
            previous_tail = "\n\n".join(content_parts)[-200:]
            chunk_head = chunk_content[:200]
            overlap = next(
                (
                    length
                    for length in range(min(len(previous_tail), len(chunk_head)), 11, -1)
                    if previous_tail.endswith(chunk_head[:length])
                ),
                0,
            )
            if overlap:
                chunk_content = chunk_content[overlap:].lstrip(" \t\r\n-–—:;,.!?。；，")

        heading_path = (chunk.heading_path or "").strip()
        if heading_path and heading_path != last_heading:
            heading_segment = heading_path.rsplit(" > ", maxsplit=1)[-1].strip()
            if (
                not chunk_content.lstrip().startswith("#")
                and not chunk_content.lstrip().startswith(heading_segment)
            ):
                content_parts.append(f"### {heading_segment}")
            last_heading = heading_path
        if chunk_content:
            content_parts.append(chunk_content)
    content = "\n\n".join(content_parts)
    data = LibraryDocumentPreviewResponse(
        document=LibraryDocumentResponse.model_validate(document),
        content=content[:120_000],
        chunks=len(chunks),
    )
    return success_response(data.model_dump(mode="json"), request_id=request.state.request_id)


@router.delete("/documents/{document_id}")
async def delete_library_document(
    document_id: UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser,
    db: Database,
    storage: Annotated[StorageProvider, Depends(get_library_storage)],
) -> dict:
    document = await _owned_document(db, document_id=document_id, user_id=user.id)
    await storage.delete(document.file_url)
    deleted_sources = await db.execute(
        delete(MemorySource).where(
            MemorySource.user_id == user.id,
            MemorySource.source_type == "library_doc",
            MemorySource.ref_id == document.id,
        )
    )
    await db.delete(document)
    if (deleted_sources.rowcount or 0) > 0:
        await request_memory_recalculation(db, user.id, background_tasks=background_tasks)
    await db.commit()
    return success_response(
        {"id": str(document_id), "deleted": True},
        request_id=request.state.request_id,
    )
