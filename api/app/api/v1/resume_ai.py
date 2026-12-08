from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Request, UploadFile

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import Resume, ResumeRevision
from app.schemas.resume import ResumeStyleConfig
from app.services.resume_ai.extractor import extract_resume_content
from app.services.resume_ai.parser import (
    MAX_RESUME_FILE_BYTES,
    ResumeDocumentError,
    parse_resume_document,
)

router = APIRouter()


def _success(request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


@router.post("/import", status_code=201)
async def import_resume(
    request: Request,
    user: CurrentUser,
    db: Database,
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    content_bytes = await file.read(MAX_RESUME_FILE_BYTES + 1)
    await file.close()
    try:
        extracted_text = parse_resume_document(file.filename or "resume.txt", content_bytes)
    except ResumeDocumentError as error:
        raise APIError(error.status_code, error.code, str(error)) from error
    try:
        content = await extract_resume_content(extracted_text)
    except Exception as error:
        raise APIError(502, 50201, "简历结构化暂时失败，请稍后重试") from error

    filename = Path(file.filename or "").stem.strip()
    title = (filename or "导入的简历")[:120]
    resume = Resume(
        user_id=user.id,
        title=title,
        template_id="atelier-clean",
        content_json=content.model_dump(mode="json"),
        style_config=ResumeStyleConfig().model_dump(mode="json"),
        version=1,
    )
    db.add(resume)
    await db.flush()
    db.add(
        ResumeRevision(
            resume_id=resume.id,
            version=1,
            content_json=content.model_dump(mode="json"),
            change_summary="从文件导入简历",
        )
    )
    await db.commit()
    await db.refresh(resume)
    return _success(
        request,
        {
            "id": str(resume.id),
            "user_id": str(resume.user_id),
            "title": resume.title,
            "template_id": resume.template_id,
            "target_job_id": None,
            "content_json": resume.content_json,
            "style_config": resume.style_config,
            "version": resume.version,
            "is_primary": resume.is_primary,
        },
    )
