from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, status
from sqlalchemy import func, select

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import Application, JobDescription, Resume
from app.schemas.applications import (
    ApplicationCreateBody,
    ApplicationMoveBody,
    ApplicationPatchBody,
)
from app.services.application_board import CARD_ORDER, INTERVIEW_STAGES, board_data, load_cards

router = APIRouter()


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


async def _save_card(db: Database, application: Application) -> dict[str, Any]:
    await db.flush()
    cards = await load_cards(db, user_id=application.user_id, application_id=application.id)
    if not cards:
        raise APIError(404, 40401, "投递记录关联信息不存在")
    await db.commit()
    return cards[0]


@router.get("/board")
async def get_application_board(
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    return _success(request, board_data(await load_cards(db, user_id=user.id)))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_application(
    body: ApplicationCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    await _check_associations(db, user_id=user.id, job_id=body.job_id, resume_id=body.resume_id)
    await _lock_user_board(db, user.id)
    position = await db.scalar(
        select(func.coalesce(func.max(Application.position_order), -1) + 1).where(
            Application.user_id == user.id,
            Application.stage == body.stage,
        )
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
    return _success(request, {**(await _save_card(db, application)), "suggest_schedule": False})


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
                .order_by(Application.stage, *CARD_ORDER)
                .with_for_update()
            )
        ).all()
    )
    application = next((row for row in rows if row.id == application_id), None)
    if application is None:
        raise APIError(404, 40401, "投递记录不存在")
    target_rows = [row for row in rows if row.stage == body.target_stage and row != application]
    if application.stage != body.target_stage:
        source_rows = [row for row in rows if row.stage == application.stage and row != application]
        for position, row in enumerate(source_rows):
            row.position_order = position
        application.stage = body.target_stage
    target_rows.insert(min(body.target_order, len(target_rows)), application)
    for position, row in enumerate(target_rows):
        row.position_order = position
    return _success(
        request,
        {
            **(await _save_card(db, application)),
            "suggest_schedule": body.target_stage in INTERVIEW_STAGES,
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
    return _success(request, await _save_card(db, application))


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
                .order_by(*CARD_ORDER)
                .with_for_update()
            )
        ).all()
    )
    for position, row in enumerate(remaining):
        row.position_order = position
    await db.commit()
    return _success(request, {"deleted": True})
