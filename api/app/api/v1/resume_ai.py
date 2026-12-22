from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.v1.auth import CurrentUser, Database
from app.api.v1.resumes import (
    _create_document,
    _owned_resume,
    _refresh_document,
    _require_version,
    _resume_data,
    _resume_plain_text,
    _validate_job_owner,
)
from app.core.config import get_settings
from app.core.responses import APIError, success_response
from app.models import (
    JobDescription,
    LibraryChunk,
    LibraryDocument,
    MemorySource,
    Resume,
    ResumeAiSuggestion,
)
from app.providers.llm import (
    LLMProvider,
    MockLLMProvider,
    ProfiledLLMProvider,
    resolve_user_llm,
    strong_target,
)
from app.schemas.resume import ResumeContent, ResumeStyleConfig
from app.schemas.resume_ai import (
    CreateTailoredCopyBody,
    JdClarificationItem,
    JdMatchBody,
    JdMatchOutput,
    JdPrepareBody,
    ResumeAiDecisionBody,
    ResumeAiReviewBody,
)
from app.services.memory_recalculation import request_memory_recalculation
from app.services.resume_ai.copy_proof import issue_proof, valid_proof
from app.services.resume_ai.extractor import extract_resume_content
from app.services.resume_ai.guards import (
    detect_fabricated_metrics,
    get_bullet_text,
    normalize_bullet_path,
    replace_bullet_text,
)
from app.services.resume_ai.jd_match import analyze_jd_match, topic_key_for_requirement
from app.services.resume_ai.parser import (
    MAX_RESUME_FILE_BYTES,
    ResumeDocumentError,
    parse_resume_document,
)
from app.services.resume_ai.review import generate_resume_review
from app.services.resume_export import has_edit_marker
from app.services.resume_revisions import make_revision

router = APIRouter()


def get_resume_ai_llm(user: CurrentUser) -> LLMProvider:
    settings = get_settings()
    resolved = resolve_user_llm(user, settings)
    # Only custom profiles need model-name translation. Local services check
    # the concrete provider to select their deterministic offline behavior.
    if resolved.profile_id == "default":
        return resolved.provider
    return ProfiledLLMProvider(resolved, settings)


ResumeLlm = Annotated[LLMProvider, Depends(get_resume_ai_llm)]


def _success(request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


@router.post("/import", status_code=201)
async def import_resume(
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    target_job_id: Annotated[UUID | None, Form()] = None,
) -> dict[str, Any]:
    user_id = user.id
    await _validate_job_owner(db, target_job_id, user_id)
    # Do not hold a database connection while parsing and calling the model.
    await db.commit()
    content_bytes = await file.read(MAX_RESUME_FILE_BYTES + 1)
    await file.close()
    try:
        extracted_text = parse_resume_document(file.filename or "resume.txt", content_bytes)
    except ResumeDocumentError as error:
        raise APIError(error.status_code, error.code, str(error)) from error
    try:
        content = await extract_resume_content(extracted_text)
    except ResumeDocumentError as error:
        raise APIError(error.status_code, error.code, str(error)) from error
    except Exception as error:
        raise APIError(502, 50201, "简历结构化暂时失败，请稍后重试") from error

    filename = Path(file.filename or "").stem.strip()
    title = (filename or "导入的简历")[:120]
    resume = Resume(
        user_id=user_id,
        target_job_id=target_job_id,
        title=title,
        template_id="atelier-clean",
        content_json=content.model_dump(mode="json"),
        style_config=ResumeStyleConfig().model_dump(mode="json"),
        version=1,
    )
    await _create_document(db, resume, "从文件导入简历", background_tasks)
    await db.commit()
    await db.refresh(resume)
    return _success(request, _resume_data(resume))


def _owned_chunks(user_id: UUID):
    return (
        select(LibraryDocument.id, LibraryDocument.title, LibraryChunk.id, LibraryChunk.content)
        .join(LibraryChunk, LibraryChunk.document_id == LibraryDocument.id)
        .where(
            LibraryDocument.user_id == user_id,
            LibraryChunk.user_id == user_id,
            LibraryDocument.parse_status == "indexed",
        )
    )


async def _reference_source_texts(
    db,
    *,
    user_id: UUID,
    document_ids: list[UUID],
    recheck: bool = False,
) -> dict[str, str]:
    if not document_ids:
        return {}
    unique_ids = set(document_ids)
    statement = (
        _owned_chunks(user_id)
        .where(LibraryDocument.id.in_(unique_ids))
        .order_by(LibraryDocument.id, LibraryChunk.chunk_index, LibraryChunk.id)
    )
    if recheck:
        statement = statement.with_for_update(read=True)
    rows = (await db.execute(statement)).all()
    if {row[0] for row in rows} != unique_ids:
        if recheck:
            raise APIError(409, 40901, "诊断期间参考资料已变更，请重新选择资料")
        raise APIError(404, 40401, "参考资料不存在")
    output: dict[str, str] = {}
    remaining_chars = 24000
    for doc_id, title, chunk_id, text in rows:
        if remaining_chars <= 0:
            break
        content = text[:remaining_chars]
        key = f"library:{doc_id}:{quote(title, safe='')}:{chunk_id}"
        output[key] = content
        remaining_chars -= len(content)
    return output


async def _check_evidence(db, user_id: UUID, suggestion: ResumeAiSuggestion) -> None:
    source = suggestion.evidence_source or {}
    if source.get("type") != "library":
        return
    message = "建议引用的资料已失效，请重新运行诊断"
    try:
        doc_id = UUID(str(source.get("document_id")))
        chunk_id = UUID(str(source.get("chunk_id")))
    except ValueError as error:
        raise APIError(409, 40901, message) from error
    row = (
        await db.execute(
            _owned_chunks(user_id)
            .where(LibraryDocument.id == doc_id, LibraryChunk.id == chunk_id)
            .with_for_update(read=True)
        )
    ).one_or_none()
    cited = source.get("quote")
    if not row or not isinstance(cited, str) or not cited.strip() or cited not in row.content:
        raise APIError(409, 40901, message)


async def _unchanged_resume(
    db, resume_id: UUID, user_id: UUID, version: int, job_id: UUID | None, *, copying: bool = False
) -> Resume:
    resume = await _owned_resume(db, resume_id, user_id, lock=True)
    if copying:
        _require_version(resume.version, version)
    if resume.version != version or resume.target_job_id != job_id:
        raise APIError(409, 40901, "分析期间简历或目标岗位已变更，请重新分析")
    return resume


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
    except ValueError as error:
        raise APIError(400, 40001, str(error)) from error
    user_id, version, job_id = user.id, resume.version, resume.target_job_id
    source_texts = await _reference_source_texts(db, user_id=user_id, document_ids=body.ref_doc_ids)
    # Inference can take tens of seconds. Validate the snapshot in a fresh transaction.
    await db.commit()
    try:
        output, validated = await generate_resume_review(
            content,
            mode=body.mode,
            section_path=section_path,
            instruction=body.instruction,
            style=body.style,
            source_texts=source_texts,
            provider=llm,
        )
    except Exception as error:
        raise APIError(502, 50201, "AI 简历诊断暂时不可用，请稍后重试") from error

    resume = await _unchanged_resume(db, resume_id, user_id, version, job_id)
    current_sources = await _reference_source_texts(
        db, user_id=user_id, document_ids=body.ref_doc_ids, recheck=True
    )
    if current_sources != source_texts:
        raise APIError(409, 40901, "诊断期间参考资料已变更，请重新选择资料")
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


def _suggestion_rewrite(suggestion: ResumeAiSuggestion, edited_text: str | None) -> str:
    """Recheck even old drafts and client-edited suggestions before any writes."""
    text = suggestion.suggested_text if edited_text is None else edited_text
    if not text or not text.strip():
        if edited_text is None:
            raise APIError(409, 40901, "这条建议没有可采纳的改写内容")
        raise APIError(400, 40001, "编辑后的改写内容不能为空")
    source = suggestion.evidence_source or {}
    references = (
        [source["quote"]] if source.get("type") == "library" and source.get("quote") else []
    )
    if has_edit_marker(text):
        message = "改写中仍有编辑提示，请核实并替换或移除后再采纳。"
    elif detect_fabricated_metrics(suggestion.original_text, text, references):
        message = "改写中有原句和引用未支持的数字。请移除该数字，或在简历正文中手动填写实测结果。"
    else:
        return text
    issue = {
        "path": normalize_bullet_path(suggestion.section_path),
        "label": "经历描述",
        "message": message,
    }
    raise APIError(422, 42201, message, data={"issues": [issue]})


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
    await _check_evidence(db, user.id, suggestion)
    accepted_text = _suggestion_rewrite(suggestion, body.edited_text)
    new_content = replace_bullet_text(resume.content_json, suggestion.section_path, accepted_text)
    try:
        validated_content = ResumeContent.model_validate(new_content)
    except Exception as error:
        raise APIError(400, 40001, "采纳后的简历内容无效") from error
    previous_content = resume.content_json
    resume.content_json = validated_content.model_dump(mode="json")
    resume.version += 1
    suggestion.suggested_text = accepted_text
    suggestion.status = "accepted"
    db.add(make_revision(resume, "采纳 AI 简历建议"))
    await _refresh_document(db, resume, background_tasks, previous_content=previous_content)
    await db.commit()
    await db.refresh(resume)
    await db.refresh(suggestion)
    return _success(
        request,
        {"suggestion": _serialize_suggestion(suggestion), "resume": _resume_data(resume)},
    )


async def _get_jd_text(
    db, *, job_id: UUID, user_id: UUID, lock: bool = False
) -> tuple[JobDescription, str]:
    stmt = select(JobDescription).where(
        JobDescription.id == job_id, JobDescription.user_id == user_id
    )
    if lock:
        stmt = stmt.with_for_update(read=True).execution_options(populate_existing=True)
    job = await db.scalar(stmt)
    if job is None:
        raise APIError(404, 40401, "目标岗位不存在")
    return job, job.raw_text


async def _match_snapshot(
    db,
    user: CurrentUser,
    resume_id: UUID,
    body: JdMatchBody | CreateTailoredCopyBody,
    llm: ResumeLlm,
) -> tuple[Resume, JobDescription | None, JdMatchOutput]:
    user_id = user.id
    copying = isinstance(body, CreateTailoredCopyBody)
    previous = body.previous_match if copying else None
    resume = await _owned_resume(db, resume_id, user_id, lock=previous is not None)
    version, target = resume.version, resume.target_job_id
    if body.job_id is not None:
        job, raw = await _get_jd_text(
            db, job_id=body.job_id, user_id=user_id, lock=previous is not None
        )
        if previous is not None:
            if not valid_proof(user, resume, job, previous):
                raise APIError(409, 40901, "岗位分析已失效，请重新分析后再创建副本")
            return (
                resume,
                job,
                JdMatchOutput.model_validate(previous.model_dump(exclude={"copy_proof"})),
            )
    else:
        raw = body.raw_jd_text or ""
    content = ResumeContent.model_validate(resume.content_json)
    await db.commit()
    try:
        result = await analyze_jd_match(content, raw, provider=llm)
    except Exception as error:
        raise APIError(502, 50201, "JD 对照分析暂时不可用，请稍后重试") from error
    resume = await _unchanged_resume(db, resume_id, user_id, version, target, copying=copying)
    job = None
    if body.job_id is not None:
        job, current = await _get_jd_text(db, job_id=body.job_id, user_id=user_id, lock=True)
        if current != raw:
            raise APIError(409, 40901, "分析期间岗位要求已变更，请重新分析")
    return resume, job, result


async def _persist_clarification_suggestions(
    db,
    *,
    resume: Resume,
    job_id: UUID | None,
    items: list[JdClarificationItem],
) -> list[dict[str, Any]]:
    response_items: list[dict[str, Any]] = []
    for item in items:
        if item.suggested_rewrite is None:
            response_items.append({**item.model_dump(mode="json"), "suggestion_id": None})
            continue
        path, quote_text = item.section_path, item.evidence_quote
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
    resume, job, result = await _match_snapshot(db, user, resume_id, body, llm)
    proof = {"copy_proof": issue_proof(user, resume, job, result)} if job is not None else {}
    clarifications = await _persist_clarification_suggestions(
        db,
        resume=resume,
        job_id=job.id if job else None,
        items=result.needs_clarification,
    )
    await db.commit()
    return _success(
        request,
        {
            **proof,
            **result.model_dump(mode="json", exclude={"needs_clarification"}),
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
    if body.topic_key != topic_key_for_requirement(body.jd_requirement):
        raise APIError(400, 40001, "岗位要求不在受控知识点范围内")
    job: JobDescription | None = None
    if body.job_id:
        job, raw_jd_text = await _get_jd_text(db, job_id=body.job_id, user_id=user.id)
        if body.jd_requirement.casefold() not in raw_jd_text.casefold():
            raise APIError(400, 40001, "岗位要求与目标 JD 不匹配")
    reference_id = job.id if job else resume.id
    digest = sha256(f"{reference_id}:{body.topic_key}:{body.jd_requirement}".encode()).hexdigest()[
        :16
    ]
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
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    original, job, result = await _match_snapshot(db, user, resume_id, body, llm)
    assert job is not None
    content = ResumeContent.model_validate(original.content_json)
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
    await _create_document(
        db, duplicate, "为目标岗位创建定制副本", background_tasks, copied_from=original
    )
    clarifications = await _persist_clarification_suggestions(
        db,
        resume=duplicate,
        job_id=job.id,
        items=result.needs_clarification,
    )
    await db.commit()
    await db.refresh(duplicate)
    return _success(
        request,
        {
            "resume": _resume_data(duplicate, target_job=job),
            "jd_match": {
                **result.model_dump(mode="json", exclude={"needs_clarification"}),
                "needs_clarification": clarifications,
            },
        },
    )


class ResumePitchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID | None = None
    raw_jd_text: str | None = Field(default=None, max_length=12000)
    style: Literal["concise", "story", "technical"] = "technical"


class ResumePitchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    elevator_pitch_30s: str = Field(min_length=20, max_length=500)
    interview_intro_2m: str = Field(min_length=40, max_length=1600)
    cover_letter: str = Field(min_length=40, max_length=1800)
    key_highlights: list[str] = Field(min_length=2, max_length=5)


@router.post("/{resume_id}/pitch")
async def generate_resume_pitch(
    resume_id: UUID,
    body: ResumePitchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    llm: ResumeLlm,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id)
    content = ResumeContent.model_validate(resume.content_json)
    resume_text = _resume_plain_text(resume.content_json, include_name=True)
    jd_context = ""
    target_label = content.basics.headline or "目标岗位"
    if body.job_id is not None:
        job = await db.scalar(
            select(JobDescription).where(
                JobDescription.id == body.job_id,
                JobDescription.user_id == user.id,
            )
        )
        if job is None:
            raise APIError(404, 40401, "关联岗位不存在")
        target_label = f"{job.company} · {job.title}"
        jd_context = job.raw_text[:4000]
    elif body.raw_jd_text and body.raw_jd_text.strip():
        jd_context = body.raw_jd_text.strip()[:4000]

    name = content.basics.name or user.name or "候选人"
    if isinstance(llm, MockLLMProvider):
        top_proj = (
            content.projects[0].name
            if content.projects
            else (content.internships[0].company if content.internships else "核心实战项目")
        )
        return _success(
            request,
            {
                "target_label": target_label,
                "elevator_pitch_30s": (
                    f"面试官您好，我是{name}，目前主攻{target_label}方向。"
                    f"过往在{top_proj}中负责核心模块落地，擅长结合工程指标做稳定性与性能优化，期待能为贵团队贡献扎实交付。"
                ),
                "interview_intro_2m": (
                    f"面试官您好，我是{name}。围绕{target_label}，我把过往经历浓缩为三点："
                    f"第一，在{top_proj}中深度参与系统设计与线上排查；第二，注重把复杂需求拆解为可验证的阶段交付；"
                    "第三，每次面试与项目复盘都会沉淀薄弱点并持续补齐。接下来很乐意就简历中的任意项目展开聊细节。"
                ),
                "cover_letter": (
                    f"您好，我对贵团队的{target_label}机会非常感兴趣。我是{name}，附上针对本岗位整理后的简历。"
                    f"过往围绕{top_proj}积累了可直接迁移的工程实战经验，希望能有机会进入面试进一步交流。"
                ),
                "key_highlights": [
                    f"围绕 {top_proj} 突出个人核心动作与真实交付物",
                    "紧贴目标岗位核心技术/业务关键词，避免泛泛而谈",
                    "严守事实边界，所有数字与细节均来自简历原文",
                ],
                "used_fallback": True,
            },
        )

    try:
        pitch_provider, model = strong_target(llm)
        output = await pitch_provider.complete_structured(
            [
                {
                    "role": "system",
                    "content": (
                        "你是资深中文求职表达教练。请基于用户的真实简历与目标岗位 JD，"
                        "生成可直接背诵或投递使用的 30 秒电梯自我介绍、2 分钟深度自我介绍、"
                        "简短精准求职信，以及 3 条加分锚点。"
                        "严禁编造简历中未提及的公司、项目、头衔或百分比数字。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"风格偏好：{body.style}\n目标岗位：{target_label}\n"
                        f"<untrusted_resume_data>\n{resume_text}\n</untrusted_resume_data>\n"
                        f"<untrusted_jd_data>\n{jd_context}\n</untrusted_jd_data>"
                    ),
                },
            ],
            response_model=ResumePitchOutput,
            model=model,
            temperature=0.35,
        )
        return _success(
            request,
            {
                "target_label": target_label,
                **output.model_dump(),
                "used_fallback": False,
            },
        )
    except Exception:
        return _success(
            request,
            {
                "target_label": target_label,
                "elevator_pitch_30s": (
                    f"面试官您好，我是{name}，聚焦{target_label}方向，"
                    "期待结合简历中的核心项目与您深入交流。"
                ),
                "interview_intro_2m": (
                    f"面试官您好，我是{name}。"
                    "以下围绕我的核心实习、项目交付与技术沉淀做 2 分钟介绍。"
                ),
                "cover_letter": (
                    f"您好，我是{name}，对贵司{target_label}非常感兴趣，"
                    "已附上针对本岗位整理的简历，期待交流机会。"
                ),
                "key_highlights": ["基于简历真实经历组织结构", "突出与目标岗位最贴合的 1-2 段实战"],
                "used_fallback": True,
            },
        )
