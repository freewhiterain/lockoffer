from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import Response
from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import (
    JobDescription,
    MemorySource,
    Resume,
    ResumeAiSuggestion,
    ResumeRevision,
)
from app.providers.pdf_renderer import render_resume_pdf, verify_print_signature
from app.schemas.resume import (
    ResumeCreateBody,
    ResumeEditPrecondition,
    ResumePatchBody,
    ResumeStyleConfig,
)
from app.services.memory_engine.source import upsert_source
from app.services.memory_recalculation import request_memory_recalculation
from app.services.resume_export import export_issues
from app.services.resume_primary import lock_selection, maintain_primary, select_primary
from app.services.resume_revisions import make_revision, restore_revision, revision_data

router = APIRouter()


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _normalized_style_config(raw: Any) -> dict[str, Any]:
    defaults = ResumeStyleConfig().model_dump(mode="json")
    if isinstance(raw, dict):
        merged = {**defaults, **{k: v for k, v in raw.items() if k in defaults and v is not None}}
        try:
            return ResumeStyleConfig.model_validate(merged).model_dump(mode="json")
        except ValueError:
            return defaults
    return defaults


def _experience_lines(item: dict[str, Any]) -> list[str]:
    header = " ".join(str(item[k]) for k in ("company", "name", "role") if item.get(k))
    lines = [header]
    stack = item.get("tech_stack")
    if isinstance(stack, list) and stack:
        lines.append("技术栈：" + ", ".join(str(t) for t in stack))
    for bullet in item.get("bullets") or []:
        if isinstance(bullet, dict) and bullet.get("text"):
            lines.append(str(bullet["text"]))
    return lines


def _resume_plain_text(content: Any) -> str:
    if not isinstance(content, dict):
        return ""
    lines: list[str] = []
    basics = content.get("basics")
    if isinstance(basics, dict):
        lines.extend(str(basics[key]) for key in ("name", "headline") if basics.get(key))
    for section in ("internships", "projects"):
        for item in content.get(section) or []:
            if isinstance(item, dict):
                lines.extend(_experience_lines(item))
    for skill in content.get("skills") or []:
        if isinstance(skill, dict) and (skill.get("category") or skill.get("items")):
            lines.append(f"{skill.get('category', '')}：{skill.get('items', '')}")
    return "\n".join(line.strip() for line in lines if line.strip())


def _resume_data(resume: Resume, *, target_job: JobDescription | None = None) -> dict[str, Any]:
    return {
        "id": str(resume.id),
        "user_id": str(resume.user_id),
        "title": resume.title,
        "template_id": resume.template_id,
        "target_job_id": str(resume.target_job_id) if resume.target_job_id else None,
        "target_job": (
            {"id": str(target_job.id), "company": target_job.company, "title": target_job.title}
            if target_job
            else None
        ),
        "content_json": resume.content_json,
        "style_config": _normalized_style_config(resume.style_config),
        "version": resume.version,
        "is_primary": resume.is_primary,
        "created_at": resume.created_at,
        "updated_at": resume.updated_at,
    }


async def _owned_resume(
    db: AsyncSession,
    resume_id: UUID,
    user_id: UUID,
    *,
    lock: bool = False,
) -> Resume:
    statement = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    if lock:
        await lock_selection(db, user_id)
        statement = statement.with_for_update().execution_options(populate_existing=True)
    resume = await db.scalar(statement)
    if resume is None:
        raise APIError(404, 40401, "简历不存在")
    return resume


def _check_edit_version(resume: Resume, expected_version: int | None) -> None:
    """Run after taking the row lock so two saves cannot both claim the same version."""
    if expected_version is None:
        if resume.version == 1:
            return
        raise APIError(
            428,
            42801,
            "请先读取最新简历，保存时带上 expected_version",
            data={"current_version": resume.version},
        )
    _require_version(resume.version, expected_version)


def _require_version(current: int, expected_version: int) -> None:
    if current != expected_version:
        raise APIError(
            409,
            40902,
            "简历已更新，请获取最新版本并合并修改",
            data={"expected_version": expected_version, "current_version": current},
        )


async def _validate_job_owner(
    db: AsyncSession, job_id: UUID | None, user_id: UUID, *, lock: bool = False
) -> None:
    if job_id is None:
        return
    statement = select(JobDescription.id).where(
        JobDescription.id == job_id, JobDescription.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update(read=True, key_share=True)
    if await db.scalar(statement) is None:
        raise APIError(404, 40401, "关联岗位不存在")


async def _invalidate_resume_sources(
    db: AsyncSession,
    resume_id: UUID,
    user_id: UUID,
    *,
    background_tasks: BackgroundTasks,
    updated_resume: Resume | None = None,
) -> None:
    await db.execute(
        update(MemorySource)
        .where(
            MemorySource.user_id == user_id,
            MemorySource.source_type.in_(("resume", "resume_claim")),
            MemorySource.ref_id == resume_id,
            MemorySource.is_superseded.is_(False),
        )
        .values(is_superseded=True)
    )
    if updated_resume is not None:
        await maintain_primary(db, updated_resume)
        summary_text = _resume_plain_text(updated_resume.content_json)
        if summary_text:
            await upsert_source(
                db,
                user_id=user_id,
                source_type="resume_claim",
                ref_id=updated_resume.id,
                version=max(1, updated_resume.version),
                occurred_at=datetime.now(UTC),
                content_text=summary_text,
            )
    await request_memory_recalculation(
        db,
        user_id,
        background_tasks=background_tasks,
    )


@router.get("")
async def list_resumes(request: Request, user: CurrentUser, db: Database) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(Resume, JobDescription)
            .outerjoin(
                JobDescription,
                and_(
                    JobDescription.id == Resume.target_job_id,
                    JobDescription.user_id == user.id,
                ),
            )
            .where(Resume.user_id == user.id)
            .order_by(Resume.updated_at.desc())
        )
    ).all()
    pending_counts = dict(
        (
            await db.execute(
                select(ResumeAiSuggestion.resume_id, func.count(ResumeAiSuggestion.id))
                .join(Resume, Resume.id == ResumeAiSuggestion.resume_id)
                .where(Resume.user_id == user.id, ResumeAiSuggestion.status == "pending")
                .group_by(ResumeAiSuggestion.resume_id)
            )
        ).all()
    )
    return _success(
        request,
        [
            {
                **_resume_data(resume, target_job=job),
                "pending_suggestions_count": pending_counts.get(resume.id, 0),
            }
            for resume, job in rows
        ],
    )


async def _create_document(db: AsyncSession, resume: Resume, summary: str) -> None:
    await lock_selection(db, resume.user_id)
    await _validate_job_owner(db, resume.target_job_id, resume.user_id, lock=True)
    await maintain_primary(db, resume)
    db.add(resume)
    await db.flush()
    db.add(make_revision(resume, summary))


@router.post("", status_code=201)
async def create_resume(
    body: ResumeCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    resume = Resume(
        user_id=user.id,
        title=body.title,
        template_id=body.template_id,
        target_job_id=body.target_job_id,
        content_json=body.content_json.model_dump(mode="json"),
        style_config=body.style_config.model_dump(mode="json"),
        version=1,
    )
    await _create_document(db, resume, "创建简历")
    await db.commit()
    await db.refresh(resume)
    return _success(request, _resume_data(resume))


@router.get("/{resume_id}")
async def get_resume(
    resume_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id)
    suggestions = (
        await db.scalars(
            select(ResumeAiSuggestion)
            .where(
                ResumeAiSuggestion.resume_id == resume.id, ResumeAiSuggestion.status == "pending"
            )
            .order_by(ResumeAiSuggestion.created_at.desc())
        )
    ).all()
    data = _resume_data(resume)
    data["pending_suggestions"] = [
        {
            "id": str(item.id),
            "section_path": item.section_path,
            "suggestion_type": item.suggestion_type,
            "original_text": item.original_text,
            "suggested_text": item.suggested_text,
            "reason": item.reason,
            "evidence_source": item.evidence_source,
        }
        for item in suggestions
    ]
    return _success(request, data)


@router.put("/{resume_id}/primary")
async def choose_primary_resume(
    resume_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id, lock=True)
    if await select_primary(db, resume):
        await request_memory_recalculation(db, user.id, background_tasks=background_tasks)
        await db.commit()
        await db.refresh(resume)
    return _success(request, _resume_data(resume))


@router.patch("/{resume_id}")
async def patch_resume(
    resume_id: UUID,
    body: ResumePatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id, lock=True)
    _check_edit_version(resume, body.expected_version)
    changes = body.model_fields_set - {"expected_version"}
    if not changes:
        return _success(request, _resume_data(resume))
    for key in ("title", "template_id", "content_json", "style_config"):
        if key in changes and getattr(body, key) is None:
            raise APIError(400, 40001, f"{key} 不能为 null")
    if "target_job_id" in changes:
        await _validate_job_owner(db, body.target_job_id, user.id)
        resume.target_job_id = body.target_job_id
    if "content_json" in changes and body.content_json is not None:
        resume.content_json = body.content_json.model_dump(mode="json")
    if "style_config" in changes and body.style_config is not None:
        resume.style_config = body.style_config.model_dump(mode="json")
    for key in ("title", "template_id"):
        if key in changes:
            setattr(resume, key, getattr(body, key))
    resume.version += 1
    db.add(make_revision(resume, "编辑简历"))
    if "content_json" in changes or "target_job_id" in changes:
        await _invalidate_resume_sources(
            db,
            resume.id,
            user.id,
            background_tasks=background_tasks,
            updated_resume=resume,
        )
    await db.commit()
    await db.refresh(resume)
    return _success(request, _resume_data(resume))


@router.post("/{resume_id}/duplicate", status_code=201)
async def duplicate_resume(
    resume_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    original = await _owned_resume(db, resume_id, user.id)
    duplicate = Resume(
        user_id=user.id,
        title=f"{original.title[:114]} · 副本",
        template_id=original.template_id,
        target_job_id=original.target_job_id,
        content_json=copy.deepcopy(original.content_json),
        style_config=copy.deepcopy(original.style_config),
        version=1,
        is_primary=False,
    )
    db.add(duplicate)
    await db.flush()
    db.add(make_revision(duplicate, "从其他简历复制"))
    await db.commit()
    await db.refresh(duplicate)
    return _success(request, _resume_data(duplicate))


@router.delete("/{resume_id}")
async def delete_resume(
    resume_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id, lock=True)
    await _invalidate_resume_sources(
        db,
        resume.id,
        user.id,
        background_tasks=background_tasks,
    )
    await maintain_primary(db, resume, deleting=True)
    await db.delete(resume)
    await db.commit()
    return _success(request, {"deleted": True})


@router.get("/{resume_id}/revisions")
async def list_resume_revisions(
    resume_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id)
    revisions = (
        await db.scalars(
            select(ResumeRevision)
            .where(ResumeRevision.resume_id == resume.id)
            .order_by(ResumeRevision.version.desc())
        )
    ).all()
    return _success(request, [revision_data(item) for item in revisions])


@router.post("/{resume_id}/revisions/{revision_id}/restore")
async def restore_resume_revision(
    resume_id: UUID,
    revision_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
    body: ResumeEditPrecondition | None = None,
) -> dict[str, Any]:
    resume = await _owned_resume(db, resume_id, user.id, lock=True)
    _check_edit_version(resume, body.expected_version if body else None)
    revision = await db.scalar(
        select(ResumeRevision).where(
            ResumeRevision.id == revision_id,
            ResumeRevision.resume_id == resume.id,
        )
    )
    if revision is None:
        raise APIError(404, 40401, "简历版本不存在")
    restore_revision(resume, revision)
    resume.version += 1
    db.add(make_revision(resume, f"恢复至 v{revision.version}"))
    await _invalidate_resume_sources(
        db,
        resume.id,
        user.id,
        background_tasks=background_tasks,
        updated_resume=resume,
    )
    await db.commit()
    await db.refresh(resume)
    return _success(request, _resume_data(resume))


def _require_export_ready(resume: Resume) -> None:
    issues = export_issues(resume.content_json)
    if issues:
        raise APIError(
            422,
            42201,
            "简历中还有待核实的编辑提示，请处理后再导出 PDF",
            data={"issues": issues},
        )


@router.get("/{resume_id}/print")
async def get_print_resume(
    resume_id: UUID,
    request: Request,
    response: Response,
    db: Database,
    token: str | None = None,
) -> dict[str, Any]:
    if not verify_print_signature(resume_id, token or ""):
        raise APIError(403, 40301, "打印链接无效或已过期")
    resume = await db.scalar(select(Resume).where(Resume.id == resume_id))
    if resume is None:
        raise APIError(404, 40401, "简历不存在")
    _require_export_ready(resume)
    response.headers["Cache-Control"] = "no-store"
    return _success(request, _resume_data(resume))


async def _verify_render_version(
    db: AsyncSession, resume_id: UUID, user_id: UUID, version: int
) -> None:
    latest = await db.scalar(
        select(Resume.version).where(Resume.id == resume_id, Resume.user_id == user_id)
    )
    if latest is None:
        raise APIError(404, 40401, "简历不存在")
    _require_version(latest, version)


@router.post("/{resume_id}/export-pdf")
async def export_resume_pdf(
    resume_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    body: ResumeEditPrecondition | None = None,
) -> Response:
    resume = await _owned_resume(db, resume_id, user.id)
    if body and body.expected_version is not None:
        _require_version(resume.version, body.expected_version)
    _require_export_ready(resume)

    # The print page loads the document on a separate database connection.
    # Release our read transaction and reject any intervening save, even if
    # the new draft prevented the page from becoming printable.
    version, style, title, user_id = resume.version, resume.style_config, resume.title, user.id
    await db.commit()
    try:
        rendered = await render_resume_pdf(resume_id, style_config=style)
    except Exception as error:
        await _verify_render_version(db, resume_id, user_id, version)
        raise APIError(500, 50001, "PDF 导出失败，请稍后重试") from error
    await _verify_render_version(db, resume_id, user_id, version)
    if isinstance(rendered, tuple):
        pdf_bytes, page_count = rendered
    else:
        pdf_bytes, page_count = rendered, 1
    if not pdf_bytes.startswith(b"%PDF-"):
        raise APIError(500, 50001, "PDF 导出失败，请稍后重试")
    filename = quote(f"{title}.pdf", safe="")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "X-Resume-Pages": str(page_count),
            "Cache-Control": "private, no-store",
        },
    )
