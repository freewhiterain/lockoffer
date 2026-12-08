from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile
from sqlalchemy import select

from app.api.v1.auth import CurrentUser, Database
from app.api.v1.resumes import _invalidate_resume_sources, _owned_resume, _resume_data
from app.core.responses import APIError, success_response
from app.models import (
    JobDescription,
    LibraryChunk,
    LibraryDocument,
    MemorySource,
    Resume,
    ResumeAiSuggestion,
    ResumeRevision,
)
from app.providers.llm import LLMProvider, create_llm_provider
from app.schemas.resume import ResumeContent, ResumeStyleConfig
from app.schemas.resume_ai import (
    CreateTailoredCopyBody,
    JdMatchBody,
    JdPrepareBody,
    ResumeAiDecisionBody,
    ResumeAiReviewBody,
)
from app.services.memory_recalculation import request_memory_recalculation
from app.services.resume_ai.extractor import extract_resume_content
from app.services.resume_ai.guards import (
    detect_fabricated_metrics,
    get_bullet_text,
    normalize_bullet_path,
    replace_bullet_text,
    sanitize_fabricated_metrics,
)
from app.services.resume_ai.jd_match import TOPIC_ALIASES, analyze_jd_match
from app.services.resume_ai.parser import (
    MAX_RESUME_FILE_BYTES,
    ResumeDocumentError,
    parse_resume_document,
)
from app.services.resume_ai.review import generate_resume_review

router = APIRouter()


def get_resume_ai_llm() -> LLMProvider:
    return create_llm_provider()


ResumeLlm = Annotated[LLMProvider, Depends(get_resume_ai_llm)]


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


async def _reference_source_texts(
    db,
    *,
    user_id: UUID,
    document_ids: list[UUID],
) -> dict[str, str]:
    if not document_ids:
        return {}
    unique_ids = set(document_ids)
    rows = (
        await db.execute(
            select(LibraryDocument, LibraryChunk)
            .join(LibraryChunk, LibraryChunk.document_id == LibraryDocument.id)
            .where(
                LibraryDocument.user_id == user_id,
                LibraryChunk.user_id == user_id,
                LibraryDocument.id.in_(unique_ids),
            )
            .order_by(LibraryDocument.id, LibraryChunk.chunk_index)
        )
    ).all()
    found_documents = {document.id for document, _ in rows}
    if found_documents != unique_ids:
        raise APIError(404, 40401, "参考资料不存在")
    output: dict[str, str] = {}
    remaining_chars = 24000
    for document, chunk in rows:
        if remaining_chars <= 0:
            break
        content = chunk.content[:remaining_chars]
        key = f"library:{document.id}:{quote(document.title, safe='')}:{chunk.id}"
        output[key] = content
        remaining_chars -= len(content)
    return output


def _serialize_suggestion(suggestion: ResumeAiSuggestion) -> dict[str, Any]:
    return {
        "id": str(suggestion.id),
        "section_path": suggestion.section_path,
        "suggestion_type": suggestion.suggestion_type,
        "original_text": suggestion.original_text,
        "suggested_text": suggestion.suggested_text,
        "reason": suggestion.reason,
        "evidence_source": suggestion.evidence_source,
        "status": suggestion.status,
    }


@router.post("/{resume_id}/ai-review")
async def review_resume(
    resume_id: UUID,
    body: ResumeAiReviewBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    llm: ResumeLlm,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id)
    try:
        content = ResumeContent.model_validate(resume.content_json)
        section_path = normalize_bullet_path(body.section_path) if body.section_path else None
        if body.mode == "rewrite_bullet" and section_path:
            get_bullet_text(content.model_dump(mode="python"), section_path)
        source_texts = await _reference_source_texts(
            db, user_id=user.id, document_ids=body.ref_doc_ids
        )
        output, validated = await generate_resume_review(
            content,
            mode=body.mode,
            section_path=section_path,
            instruction=body.instruction,
            style=body.style,
            source_texts=source_texts,
            provider=llm,
        )
    except APIError:
        raise
    except ValueError as error:
        raise APIError(400, 40001, str(error)) from error
    except Exception as error:
        raise APIError(502, 50201, "AI 简历诊断暂时不可用，请稍后重试") from error

    suggestions: list[ResumeAiSuggestion] = []
    for item in validated:
        suggestion = ResumeAiSuggestion(
            resume_id=resume.id,
            job_id=resume.target_job_id,
            section_path=item.section_path,
            suggestion_type=item.draft.suggestion_type,
            original_text=item.draft.original_text,
            suggested_text=item.draft.suggested_text,
            reason=item.draft.reason,
            evidence_source=item.evidence_source,
            status="pending",
        )
        db.add(suggestion)
        suggestions.append(suggestion)
    await db.commit()
    for suggestion in suggestions:
        await db.refresh(suggestion)
    return _success(
        request,
        {
            "summary_note": output.summary_note,
            "suggestions": [_serialize_suggestion(item) for item in suggestions],
        },
    )


@router.post("/{resume_id}/suggestions/{suggestion_id}/decide")
async def decide_resume_suggestion(
    resume_id: UUID,
    suggestion_id: UUID,
    body: ResumeAiDecisionBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id, lock=True)
    suggestion = await db.scalar(
        select(ResumeAiSuggestion).where(
            ResumeAiSuggestion.id == suggestion_id,
            ResumeAiSuggestion.resume_id == resume.id,
        )
    )
    if suggestion is None:
        raise APIError(404, 40401, "简历建议不存在")
    if suggestion.status != "pending":
        raise APIError(409, 40901, "这条建议已经处理过")
    if body.action == "reject":
        suggestion.status = "rejected"
        await db.commit()
        return _success(request, {"suggestion": _serialize_suggestion(suggestion), "resume": None})

    try:
        current_text = get_bullet_text(resume.content_json, suggestion.section_path)
    except ValueError as error:
        raise APIError(409, 40901, "建议指向的简历段落已不存在") from error
    if current_text != suggestion.original_text:
        raise APIError(409, 40901, "建议生成后原文已修改，请重新运行诊断")
    accepted_text = body.edited_text if body.edited_text is not None else suggestion.suggested_text
    if accepted_text is None:
        raise APIError(409, 40901, "这条建议没有可采纳的改写内容")
    if body.edited_text is None:
        evidence_quote = str(suggestion.evidence_source.get("quote", ""))
        if detect_fabricated_metrics(current_text, accepted_text, [evidence_quote]):
            accepted_text = sanitize_fabricated_metrics(
                current_text, accepted_text, [evidence_quote]
            )
            suggestion.suggestion_type = "metric_missing"
    new_content = replace_bullet_text(resume.content_json, suggestion.section_path, accepted_text)
    try:
        validated_content = ResumeContent.model_validate(new_content)
    except Exception as error:
        raise APIError(400, 40001, "采纳后的简历内容无效") from error
    resume.content_json = validated_content.model_dump(mode="json")
    resume.version += 1
    suggestion.suggested_text = accepted_text
    suggestion.status = "accepted"
    db.add(
        ResumeRevision(
            resume_id=resume.id,
            version=resume.version,
            content_json=resume.content_json,
            change_summary="采纳 AI 简历建议",
        )
    )
    await _invalidate_resume_sources(
        db,
        resume.id,
        user.id,
        background_tasks=background_tasks,
    )
    await db.commit()
    await db.refresh(resume)
    await db.refresh(suggestion)
    return _success(
        request,
        {"suggestion": _serialize_suggestion(suggestion), "resume": _resume_data(resume)},
    )


async def _get_jd_text(db, *, job_id: UUID, user_id: UUID) -> tuple[JobDescription, str]:
    job = await db.scalar(
        select(JobDescription).where(JobDescription.id == job_id, JobDescription.user_id == user_id)
    )
    if job is None:
        raise APIError(404, 40401, "目标岗位不存在")
    return job, job.raw_text


async def _persist_clarification_suggestions(
    db,
    *,
    resume: Resume,
    job_id: UUID | None,
    items: list[tuple[Any, str, str]],
) -> list[dict[str, Any]]:
    response_items: list[dict[str, Any]] = []
    for item, path, quote_text in items:
        suggestion = ResumeAiSuggestion(
            resume_id=resume.id,
            job_id=job_id,
            section_path=path,
            suggestion_type="jd_match",
            original_text=item.current_resume_text,
            suggested_text=item.suggested_rewrite,
            reason=item.reason,
            evidence_source={"type": "resume", "section_path": path, "quote": quote_text},
            status="pending",
        )
        db.add(suggestion)
        await db.flush()
        response_items.append({**item.model_dump(mode="json"), "suggestion_id": str(suggestion.id)})
    return response_items


@router.post("/{resume_id}/jd-match")
async def match_resume_to_jd(
    resume_id: UUID,
    body: JdMatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    llm: ResumeLlm,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id)
    job: JobDescription | None = None
    if body.job_id:
        job, raw_jd_text = await _get_jd_text(db, job_id=body.job_id, user_id=user.id)
    else:
        raw_jd_text = body.raw_jd_text or ""
    try:
        content = ResumeContent.model_validate(resume.content_json)
        result = await analyze_jd_match(content, raw_jd_text, provider=llm)
    except Exception as error:
        raise APIError(502, 50201, "JD 对照分析暂时不可用，请稍后重试") from error
    clarifications = await _persist_clarification_suggestions(
        db,
        resume=resume,
        job_id=job.id if job else None,
        items=result.clarification_items,
    )
    await db.commit()
    return _success(
        request,
        {
            **result.output.model_dump(mode="json", exclude={"needs_clarification"}),
            "needs_clarification": clarifications,
        },
    )


@router.post("/{resume_id}/jd-match/prepare")
async def add_jd_gap_to_preparation(
    resume_id: UUID,
    body: JdPrepareBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id)
    if body.topic_key not in TOPIC_ALIASES:
        raise APIError(400, 40001, "岗位要求不在受控知识点范围内")
    job: JobDescription | None = None
    if body.job_id:
        job, raw_jd_text = await _get_jd_text(db, job_id=body.job_id, user_id=user.id)
        if body.jd_requirement.casefold() not in raw_jd_text.casefold():
            raise APIError(400, 40001, "岗位要求与目标 JD 不匹配")
    reference_id = job.id if job else resume.id
    digest = sha256(
        f"{reference_id}:{body.topic_key}:{body.jd_requirement}".encode()
    ).hexdigest()[:16]
    source_key = f"jd_target:{user.id}:{body.topic_key[:45]}:{digest}"
    source = await db.scalar(select(MemorySource).where(MemorySource.source_key == source_key))
    created = source is None
    if source is None:
        source = MemorySource(
            source_key=source_key,
            user_id=user.id,
            source_type="jd_target",
            ref_id=reference_id,
            version=1,
            reliability=0.0,
            occurred_at=datetime.now(UTC),
            content_text=body.jd_requirement,
        )
        db.add(source)
        await request_memory_recalculation(
            db,
            user.id,
            background_tasks=background_tasks,
        )
        await db.commit()
        await db.refresh(source)
    return _success(
        request,
        {"topic_key": body.topic_key, "reliability": 0.0, "created": created},
    )


@router.post("/{resume_id}/create-tailored-copy", status_code=201)
async def create_tailored_resume_copy(
    resume_id: UUID,
    body: CreateTailoredCopyBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    llm: ResumeLlm,
) -> dict[str, Any]:
    original = await _owned_resume(db, resume_id, user.id)
    job, raw_jd_text = await _get_jd_text(db, job_id=body.job_id, user_id=user.id)
    content = ResumeContent.model_validate(original.content_json)
    try:
        result = await analyze_jd_match(content, raw_jd_text, provider=llm)
    except Exception as error:
        raise APIError(502, 50201, "JD 对照分析暂时不可用，请稍后重试") from error
    duplicate = Resume(
        user_id=user.id,
        title=f"{original.title[:90]} · {job.company[:20]} 定制版",
        template_id=original.template_id,
        target_job_id=job.id,
        content_json=content.model_dump(mode="json"),
        style_config=original.style_config,
        version=1,
        is_primary=False,
    )
    db.add(duplicate)
    await db.flush()
    db.add(
        ResumeRevision(
            resume_id=duplicate.id,
            version=1,
            content_json=duplicate.content_json,
            change_summary="为目标岗位创建定制副本",
        )
    )
    clarifications = await _persist_clarification_suggestions(
        db,
        resume=duplicate,
        job_id=job.id,
        items=result.clarification_items,
    )
    await db.commit()
    await db.refresh(duplicate)
    return _success(
        request,
        {
            "resume": _resume_data(duplicate, target_job=job),
            "jd_match": {
                **result.output.model_dump(mode="json", exclude={"needs_clarification"}),
                "needs_clarification": clarifications,
            },
        },
    )
