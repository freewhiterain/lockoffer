from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, status
from sqlalchemy import func, select

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import Application, InterviewSchedule, JobDescription, Resume
from app.schemas.applications import (
    ApplicationCreateBody,
    ApplicationMoveBody,
    ApplicationPatchBody,
)

router = APIRouter()

_STAGE_COLUMNS = (
    {"id": "wishlist", "title": "待投递", "stages": ("wishlist",)},
    {"id": "applied", "title": "已投递 / 筛选中", "stages": ("applied", "screening")},
    {"id": "written_test", "title": "笔试 / 测评", "stages": ("written_test",)},
    {"id": "interview_1", "title": "一面", "stages": ("interview_1",)},
    {"id": "interview_2_3", "title": "二面 / 三面", "stages": ("interview_2", "interview_3")},
    {"id": "hr", "title": "HR 面", "stages": ("hr",)},
    {
        "id": "offer_archived",
        "title": "Offer / 已归档",
        "stages": ("offer", "rejected", "archived"),
    },
)
_INTERVIEW_STAGES = {"interview_1", "interview_2", "interview_3", "hr"}
_CLOSED_STAGES = {"offer", "rejected", "archived"}


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


async def _lock_user_board(db, user_id: UUID) -> None:
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"application-board:{user_id}", 0)))
    )


async def _owned_application(db, *, user_id: UUID, application_id: UUID) -> Application:
    application = await db.scalar(
        select(Application).where(
            Application.id == application_id,
            Application.user_id == user_id,
        )
    )
    if application is None:
        raise APIError(404, 40401, "投递记录不存在")
    return application


async def _check_associations(db, *, user_id: UUID, job_id: UUID, resume_id: UUID | None) -> None:
    job_exists = await db.scalar(
        select(JobDescription.id).where(
            JobDescription.id == job_id,
            JobDescription.user_id == user_id,
        )
    )
    if job_exists is None:
        raise APIError(404, 40401, "JD 不存在")
    if resume_id is not None:
        resume_exists = await db.scalar(
            select(Resume.id).where(Resume.id == resume_id, Resume.user_id == user_id)
        )
        if resume_exists is None:
            raise APIError(404, 40401, "所选简历不存在")


async def _application_data(db, application: Application) -> dict[str, Any]:
    row = (
        await db.execute(
            select(JobDescription, Resume)
            .select_from(Application)
            .join(
                JobDescription,
                (JobDescription.id == application.job_id)
                & (JobDescription.user_id == application.user_id),
            )
            .outerjoin(
                Resume,
                (Resume.id == application.resume_id) & (Resume.user_id == application.user_id),
            )
            .where(Application.id == application.id, Application.user_id == application.user_id)
        )
    ).first()
    if row is None:
        raise APIError(404, 40401, "投递记录关联信息不存在")
    job, resume = row
    next_interview = await db.scalar(
        select(InterviewSchedule.start_at)
        .where(
            InterviewSchedule.user_id == application.user_id,
            InterviewSchedule.application_id == application.id,
            InterviewSchedule.status == "upcoming",
            InterviewSchedule.start_at >= datetime.now(UTC),
        )
        .order_by(InterviewSchedule.start_at)
        .limit(1)
    )
    return {
        "id": str(application.id),
        "job_id": str(job.id),
        "company": job.company,
        "title": job.title,
        "role_category": job.role_category,
        "employment_type": job.employment_type,
        "stage": application.stage,
        "position_order": application.position_order,
        "resume_id": str(resume.id) if resume else None,
        "resume_title": resume.title if resume else None,
        "resume_version": resume.version if resume else None,
        "deadline_at": application.deadline_at,
        "next_interview_at": next_interview,
        "notes": application.notes,
    }


@router.get("/board")
async def get_application_board(
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    rows = list(
        (
            await db.scalars(
                select(Application)
                .where(Application.user_id == user.id)
                .order_by(Application.stage, Application.position_order, Application.created_at)
            )
        ).all()
    )
    items = [await _application_data(db, application) for application in rows]
    known_stages = {stage for column in _STAGE_COLUMNS for stage in column["stages"]}
    for item in items:
        if item["stage"] not in known_stages:
            item["stage"] = "archived"
    by_stage: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        by_stage.setdefault(item["stage"], []).append(item)
    total = len(items)
    interviewed = sum(item["stage"] in _INTERVIEW_STAGES | {"offer"} for item in items)
    metrics = {
        "total": total,
        "active": sum(item["stage"] not in _CLOSED_STAGES for item in items),
        "interviewed": interviewed,
        "offers": sum(item["stage"] == "offer" for item in items),
        "interview_rate": round(interviewed * 100 / total, 1) if total else 0.0,
    }
    columns = [
        {
            "id": column["id"],
            "title": column["title"],
            "stages": list(column["stages"]),
            "items": [item for stage in column["stages"] for item in by_stage.get(stage, [])],
        }
        for column in _STAGE_COLUMNS
    ]
    return _success(request, {"metrics": metrics, "columns": columns})


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_application(
    body: ApplicationCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    await _check_associations(db, user_id=user.id, job_id=body.job_id, resume_id=body.resume_id)
    await _lock_user_board(db, user.id)
    position = (
        int(
            await db.scalar(
                select(func.coalesce(func.max(Application.position_order), -1)).where(
                    Application.user_id == user.id,
                    Application.stage == body.stage,
                )
            )
            or -1
        )
        + 1
    )
    application = Application(
        user_id=user.id,
        job_id=body.job_id,
        resume_id=body.resume_id,
        stage=body.stage,
        position_order=position,
        deadline_at=body.deadline_at,
        notes=body.notes,
    )
    db.add(application)
    await db.commit()
    await db.refresh(application)
    return _success(
        request, {**(await _application_data(db, application)), "suggest_schedule": False}
    )


@router.patch("/{application_id}/move")
async def move_application(
    application_id: UUID,
    body: ApplicationMoveBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    await _lock_user_board(db, user.id)
    rows = list(
        (
            await db.scalars(
                select(Application)
                .where(Application.user_id == user.id)
                .order_by(Application.stage, Application.position_order, Application.id)
                .with_for_update()
            )
        ).all()
    )
    application = next((row for row in rows if row.id == application_id), None)
    if application is None:
        raise APIError(404, 40401, "投递记录不存在")
    source_stage = application.stage
    source_rows = [row for row in rows if row.stage == source_stage]
    target_rows = [row for row in rows if row.stage == body.target_stage]
    if source_stage == body.target_stage:
        target_rows = source_rows
        target_rows.remove(application)
        target_rows.insert(min(body.target_order, len(target_rows)), application)
    else:
        source_rows.remove(application)
        target_rows.insert(min(body.target_order, len(target_rows)), application)
        application.stage = body.target_stage
    for position, row in enumerate(source_rows):
        row.position_order = position
    for position, row in enumerate(target_rows):
        row.position_order = position
    await db.commit()
    await db.refresh(application)
    return _success(
        request,
        {
            **(await _application_data(db, application)),
            "suggest_schedule": body.target_stage in _INTERVIEW_STAGES,
        },
    )


@router.patch("/{application_id}")
async def patch_application(
    application_id: UUID,
    body: ApplicationPatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    application = await _owned_application(db, user_id=user.id, application_id=application_id)
    if "resume_id" in body.model_fields_set and body.resume_id is not None:
        resume_exists = await db.scalar(
            select(Resume.id).where(Resume.id == body.resume_id, Resume.user_id == user.id)
        )
        if resume_exists is None:
            raise APIError(404, 40401, "所选简历不存在")
    for field in body.model_fields_set:
        setattr(application, field, getattr(body, field))
    await db.commit()
    await db.refresh(application)
    return _success(request, await _application_data(db, application))


@router.delete("/{application_id}")
async def delete_application(
    application_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    await _lock_user_board(db, user.id)
    application = await _owned_application(db, user_id=user.id, application_id=application_id)
    stage = application.stage
    await db.delete(application)
    await db.flush()
    remaining = list(
        (
            await db.scalars(
                select(Application)
                .where(Application.user_id == user.id, Application.stage == stage)
                .order_by(Application.position_order, Application.id)
                .with_for_update()
            )
        ).all()
    )
    for position, row in enumerate(remaining):
        row.position_order = position
    await db.commit()
    return _success(request, {"deleted": True})
