from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from app.api.v1.auth import CurrentUser, Database
from app.core.config import get_settings
from app.core.responses import APIError, success_response
from app.models import (
    Application,
    AsyncJob,
    JobDescription,
    MemorySource,
)
from app.providers.llm import (
    LLMProvider,
    MockLLMProvider,
    ProfiledLLMProvider,
    resolve_user_llm,
)
from app.schemas.jobs import (
    JobApplicationSummary,
    JobParseBody,
    JobParseOutput,
    JobPatchBody,
    JobResponse,
    ManualJobBody,
)
from app.schemas.memory import AsyncJobResponse
from app.services.application_board import display_stage
from app.services.interview_engine.directions import match_role, role_expression
from app.services.jd_fetcher import extract_jd_text, fetch_jd_html
from app.services.job_intake import parse_job_text, requirements_for_editor
from app.services.memory_engine.source import upsert_source
from app.services.memory_recalculation import request_memory_recalculation

router = APIRouter()


def get_jobs_llm(user: CurrentUser) -> LLMProvider | None:
    resolved = resolve_user_llm(user)
    if isinstance(resolved.provider, MockLLMProvider):
        return None
    return ProfiledLLMProvider(resolved, get_settings())


JobsLlm = Annotated[LLMProvider | None, Depends(get_jobs_llm)]


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _job_data(
    job: JobDescription,
    applications: list[Application] | None = None,
) -> dict[str, Any]:
    return JobResponse(
        id=job.id,
        company=job.company,
        title=job.title,
        role_category=job.role_category,
        role_key=match_role(job.role_category) or match_role(job.title),
        employment_type=job.employment_type,
        city=job.city,
        salary_range=job.salary_range,
        source_url=job.source_url,
        raw_text=job.raw_text,
        parsed_requirements=requirements_for_editor(job.parsed_requirements),
        created_at=job.created_at,
        updated_at=job.updated_at,
        applications=[
            JobApplicationSummary(
                id=application.id,
                stage=display_stage(application.stage),
                resume_id=application.resume_id,
                deadline_at=application.deadline_at,
            )
            for application in applications or []
        ],
    ).model_dump(mode="json")


async def _owned_job(db, *, user_id: UUID, job_id: UUID) -> JobDescription:
    job = await db.scalar(
        select(JobDescription).where(
            JobDescription.id == job_id,
            JobDescription.user_id == user_id,
        )
    )
    if job is None:
        raise APIError(404, 40401, "JD 不存在")
    return job


async def _job_detail(db, job: JobDescription, *, user_id: UUID) -> dict[str, Any]:
    applications = list(
        (
            await db.scalars(
                select(Application)
                .where(
                    Application.job_id == job.id,
                    Application.user_id == user_id,
                )
                .order_by(Application.created_at.desc())
            )
        ).all()
    )
    return _job_data(job, applications)


@router.get("")
async def list_jobs(
    request: Request,
    user: CurrentUser,
    db: Database,
    q: str | None = None,
    role_category: str | None = None,
    employment_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    if not 1 <= page <= 1_000_000 or not 1 <= page_size <= 100:
        raise APIError(400, 40001, "分页参数无效")
    statement = select(JobDescription).where(JobDescription.user_id == user.id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        condition = (
            JobDescription.company.ilike(pattern)
            | JobDescription.title.ilike(pattern)
            | JobDescription.raw_text.ilike(pattern)
        )
        statement = statement.where(condition)
    if role_category and role_category.strip():
        role = match_role(role_category)
        if role:
            resolved = func.coalesce(
                role_expression(JobDescription.role_category), role_expression(JobDescription.title)
            )
            statement = statement.where(resolved == role)
        else:
            statement = statement.where(JobDescription.role_category == role_category.strip())
    if employment_type:
        statement = statement.where(JobDescription.employment_type == employment_type)
    count_statement = statement.with_only_columns(func.count(JobDescription.id))
    total = int(await db.scalar(count_statement) or 0)
    rows = list(
        (
            await db.scalars(
                statement.order_by(JobDescription.created_at.desc(), JobDescription.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return _success(
        request,
        {
            "items": [_job_data(job) for job in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        },
    )


@router.post("/parse")
async def parse_job_description(
    body: JobParseBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
    provider: JobsLlm,
) -> dict[str, Any]:
    source_url: str | None = None
    raw_text = body.raw_text
    if body.source_url is not None:
        source_url = body.source_url
        try:
            _, content_type, content = await fetch_jd_html(source_url)
            raw_text = extract_jd_text(content, content_type)
        except ValueError as error:
            raise APIError(422, 42201, str(error)) from error
        except Exception as error:
            raise APIError(422, 42201, "招聘页读取失败，请直接复制 JD 文本粘贴") from error
    if raw_text is None or len(raw_text.strip()) < 30:
        raise APIError(422, 42201, "未提取到足够的 JD 正文，请直接复制 JD 文本粘贴")
    if len(raw_text) > 40000:
        raise APIError(422, 42201, "招聘正文超过 40000 字，请精简后粘贴")
    return await _create_job(
        db, request, user, background_tasks, raw_text, source_url=source_url, provider=provider
    )


@router.post("")
async def save_manual_job(
    body: ManualJobBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    parsed = JobParseOutput.model_validate(body.model_dump(exclude={"raw_text"}))
    if parsed.role_category == "unspecified":
        parsed.role_category = match_role(parsed.title) or "unspecified"
    return await _create_job(db, request, user, background_tasks, body.raw_text, manual=parsed)


@router.post("/{job_id}/reparse")
async def preview_job_changes(
    job_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    provider: JobsLlm,
) -> dict[str, Any]:
    """Return a suggested PATCH payload without replacing user edits or memory."""
    job = await _owned_job(db, user_id=user.id, job_id=job_id)
    parsed = await parse_job_text(job.raw_text, provider)
    changes = {
        key: value
        for key, value in parsed.model_dump(mode="json").items()
        if value not in (None, "unspecified", []) and value != getattr(job, key)
    }
    return _success(
        request,
        {
            "id": str(job.id),
            "parse_method": "rules" if provider is None else "model",
            "proposed_changes": changes,
        },
    )


async def _create_job(
    db: Database,
    request: Request,
    user: CurrentUser,
    background_tasks: BackgroundTasks,
    raw_text: str,
    *,
    source_url: str | None = None,
    provider: LLMProvider | None = None,
    manual: JobParseOutput | None = None,
) -> dict[str, Any] | JSONResponse:
    normalized_text = raw_text.replace("\r\n", "\n").strip()
    input_hash = sha256(normalized_text.encode("utf-8")).hexdigest()
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"{user.id}:{input_hash}", 0)))
    )
    cached = await db.scalar(
        select(JobDescription).where(
            JobDescription.user_id == user.id,
            JobDescription.input_hash == input_hash,
        )
    )
    if cached is not None:
        if manual and (manual.company, manual.title) != (cached.company, cached.title):
            raise APIError(
                409,
                40903,
                "该原文已关联其他岗位，请核对原文或编辑已保存的岗位",
                data={"job_id": str(cached.id)},
            )
        return _success(request, {**_job_data(cached), "cached": True})

    parsed = manual or await parse_job_text(normalized_text, provider)
    method = "manual" if manual else "rules" if provider is None else "model"
    job = JobDescription(
        user_id=user.id,
        company=parsed.company,
        title=parsed.title,
        role_category=parsed.role_category,
        employment_type=parsed.employment_type,
        city=parsed.city,
        salary_range=parsed.salary_range,
        source_url=source_url,
        raw_text=normalized_text,
        parsed_requirements=[item.model_dump(mode="json") for item in parsed.parsed_requirements],
        input_hash=input_hash,
    )
    db.add(job)
    await db.flush()
    await upsert_source(
        db,
        user_id=user.id,
        source_type="jd_target",
        ref_id=job.id,
        version=1,
        occurred_at=datetime.now(UTC),
        content_text=normalized_text,
    )
    await request_memory_recalculation(db, user.id, background_tasks=background_tasks)
    await db.commit()
    await db.refresh(job)
    return JSONResponse(
        status_code=201,
        content=_success(request, {**_job_data(job), "cached": False, "parse_method": method}),
    )


@router.get("/{job_id}")
async def get_job_status(
    job_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    task = await db.scalar(
        select(AsyncJob).where(AsyncJob.id == job_id, AsyncJob.user_id == user.id)
    )
    if task is not None:
        data = AsyncJobResponse(
            id=task.id,
            job_type=task.job_type,
            status=task.status,
            progress=task.progress,
            result=task.result,
            error_message=task.error_message,
            created_at=task.created_at,
            updated_at=task.updated_at,
        ).model_dump(mode="json")
        return _success(request, data)
    job = await _owned_job(db, user_id=user.id, job_id=job_id)
    return _success(request, await _job_detail(db, job, user_id=user.id))


@router.patch("/{job_id}")
async def patch_job_description(
    job_id: UUID,
    body: JobPatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    job = await _owned_job(db, user_id=user.id, job_id=job_id)
    changes = body.model_dump(mode="json", exclude_unset=True)
    # Validate the complete patch before staging any changes on the ORM object.
    for field, value in changes.items():
        if value is None and field not in {"city", "salary_range"}:
            raise APIError(400, 40001, f"{field} 不能为空")
    for field, value in changes.items():
        setattr(job, field, value)
    if "parsed_requirements" in changes:
        current_source = await db.scalar(
            select(MemorySource)
            .where(
                MemorySource.user_id == user.id,
                MemorySource.source_type == "jd_target",
                MemorySource.ref_id == job.id,
                MemorySource.is_superseded.is_(False),
            )
            .order_by(MemorySource.version.desc())
            .limit(1)
        )
        if current_source is not None:
            await upsert_source(
                db,
                user_id=user.id,
                source_type="jd_target",
                ref_id=job.id,
                version=current_source.version + 1,
                occurred_at=datetime.now(UTC),
                content_text="\n".join(
                    [job.raw_text, *(item["text"] for item in job.parsed_requirements)]
                ),
            )
            await request_memory_recalculation(db, user.id, background_tasks=background_tasks)
    await db.commit()
    await db.refresh(job)
    return _success(request, _job_data(job))


@router.delete("/{job_id}")
async def delete_job_description(
    job_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    job = await _owned_job(db, user_id=user.id, job_id=job_id)
    sources = list(
        (
            await db.scalars(
                select(MemorySource).where(
                    MemorySource.user_id == user.id,
                    MemorySource.source_type == "jd_target",
                    MemorySource.ref_id == job.id,
                )
            )
        ).all()
    )
    for source in sources:
        await db.delete(source)
    await db.delete(job)
    if sources:
        await request_memory_recalculation(db, user.id, background_tasks=background_tasks)
    await db.commit()
    return _success(request, {"deleted": True})
