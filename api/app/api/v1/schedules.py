from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import and_, func, select

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import Application, InterviewSchedule, JobDescription, SprintPack
from app.schemas.schedules import ScheduleCreateBody, SchedulePatchBody
from app.services.interview_engine.sprint import current_sprint_packs

router = APIRouter()


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _schedule_data(
    schedule: InterviewSchedule,
    application: Application | None,
    job: JobDescription | None,
    *,
    has_sprint_pack: bool,
) -> dict[str, Any]:
    return {
        "id": str(schedule.id),
        "application_id": str(application.id) if application else None,
        "title": schedule.title,
        "event_type": schedule.event_type,
        "start_at": schedule.start_at,
        "end_at": schedule.end_at,
        "location_or_link": schedule.location_or_link,
        "status": schedule.status,
        "company": job.company if job else None,
        "job_title": job.title if job else None,
        "has_sprint_pack": has_sprint_pack,
    }


async def _owned_schedule(db, *, user_id: UUID, schedule_id: UUID, lock: bool = False):
    statement = select(InterviewSchedule).where(
        InterviewSchedule.id == schedule_id,
        InterviewSchedule.user_id == user_id,
    )
    if lock:
        statement = statement.with_for_update()
    schedule = await db.scalar(statement)
    if schedule is None:
        raise APIError(404, 40401, "日程不存在")
    return schedule


async def _check_application(db, *, user_id: UUID, application_id: UUID | None) -> None:
    if application_id is None:
        return
    owned_id = await db.scalar(
        select(Application.id).where(
            Application.id == application_id,
            Application.user_id == user_id,
        )
    )
    if owned_id is None:
        raise APIError(404, 40401, "关联投递记录不存在")


async def _lock_user_schedule_window(db, user_id: UUID) -> None:
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"schedule-window:{user_id}", 0)))
    )


async def _ensure_available(
    db,
    *,
    user_id: UUID,
    start_at: datetime,
    end_at: datetime,
    exclude_id: UUID | None = None,
) -> None:
    event = InterviewSchedule
    statement = select(event.id, event.title, event.start_at, event.end_at).where(
        event.user_id == user_id,
        event.status == "upcoming",
        event.end_at > start_at,
    )
    if exclude_id is not None:
        statement = statement.where(event.id != exclude_id)

    # Scan half-open intervals in order. Later events can block a suggested slot
    # without conflicting with the original one.
    duration = end_at - start_at
    candidate = start_at
    conflicts = []
    rows = await db.stream(statement.order_by(event.start_at, event.id))
    try:
        async for row in rows:
            if row.start_at >= candidate + duration:
                break
            if row.start_at < end_at:
                conflicts.append(
                    {
                        "id": str(row.id),
                        "title": row.title,
                        "start_at": row.start_at.isoformat(),
                        "end_at": row.end_at.isoformat(),
                    }
                )
            candidate = max(candidate, row.end_at)
    finally:
        await rows.close()
    if conflicts:
        raise APIError(
            409,
            40901,
            "面试日程时间冲突",
            data={
                "conflicting_event": conflicts[0],
                "conflicting_events": conflicts,
                "next_available": {
                    "start_at": candidate.isoformat(),
                    "end_at": (candidate + duration).isoformat(),
                },
            },
        )


def _schedule_query(user_id: UUID):
    has_pack = (
        current_sprint_packs(user_id)
        .where(SprintPack.application_id == InterviewSchedule.application_id)
        .correlate(InterviewSchedule)
        .exists()
    )
    return (
        select(InterviewSchedule, Application, JobDescription, has_pack)
        .outerjoin(
            Application,
            and_(
                Application.id == InterviewSchedule.application_id, Application.user_id == user_id
            ),
        )
        .outerjoin(
            JobDescription,
            and_(JobDescription.id == Application.job_id, JobDescription.user_id == user_id),
        )
        .where(InterviewSchedule.user_id == user_id)
    )


async def _schedule_with_relations(db, *, user_id: UUID, schedule_id: UUID) -> dict[str, Any]:
    query = _schedule_query(user_id).where(InterviewSchedule.id == schedule_id)
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise APIError(404, 40401, "日程不存在")
    event, application, job, has_pack = row
    return _schedule_data(event, application, job, has_sprint_pack=has_pack)


@router.get("/{schedule_id}")
async def read_schedule(
    schedule_id: UUID, request: Request, user: CurrentUser, db: Database
) -> dict[str, Any]:
    return _success(
        request, await _schedule_with_relations(db, user_id=user.id, schedule_id=schedule_id)
    )


@router.get("")
async def list_schedules(
    request: Request,
    user: CurrentUser,
    db: Database,
    from_: Annotated[datetime, Query(alias="from")],
    to: Annotated[datetime, Query()],
) -> dict[str, Any]:
    if (
        from_.tzinfo is None
        or from_.utcoffset() is None
        or to.tzinfo is None
        or to.utcoffset() is None
        or from_ >= to
    ):
        raise APIError(400, 40001, "日程查询范围必须是有效的带时区时间区间")
    query = (
        _schedule_query(user.id)
        .where(InterviewSchedule.start_at < to, InterviewSchedule.end_at > from_)
        .order_by(InterviewSchedule.start_at, InterviewSchedule.id)
    )
    return _success(
        request,
        [
            _schedule_data(event, application, job, has_sprint_pack=has_pack)
            for event, application, job, has_pack in await db.execute(query)
        ],
    )


@router.post("", status_code=201)
async def create_schedule(
    body: ScheduleCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    await _check_application(db, user_id=user.id, application_id=body.application_id)
    await _lock_user_schedule_window(db, user.id)
    if body.status == "upcoming" and not body.force_overlap:
        await _ensure_available(
            db,
            user_id=user.id,
            start_at=body.start_at,
            end_at=body.end_at,
        )
    schedule = InterviewSchedule(
        user_id=user.id,
        application_id=body.application_id,
        title=body.title,
        event_type=body.event_type,
        start_at=body.start_at,
        end_at=body.end_at,
        location_or_link=body.location_or_link,
        status=body.status,
    )
    db.add(schedule)
    await db.commit()
    await db.refresh(schedule)
    return _success(
        request, await _schedule_with_relations(db, user_id=user.id, schedule_id=schedule.id)
    )


@router.patch("/{schedule_id}")
async def patch_schedule(
    schedule_id: UUID,
    body: SchedulePatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    schedule = await _owned_schedule(db, user_id=user.id, schedule_id=schedule_id, lock=True)
    await _lock_user_schedule_window(db, user.id)
    if "application_id" in body.model_fields_set:
        await _check_application(db, user_id=user.id, application_id=body.application_id)
    next_start = body.start_at if "start_at" in body.model_fields_set else schedule.start_at
    next_end = body.end_at if "end_at" in body.model_fields_set else schedule.end_at
    next_status = body.status if "status" in body.model_fields_set else schedule.status
    for field in body.model_fields_set - {"force_overlap", "application_id", "location_or_link"}:
        if getattr(body, field) is None:
            raise APIError(400, 40001, f"{field} 不能为空")
    if next_end <= next_start:
        raise APIError(400, 40001, "日程结束时间必须晚于开始时间")
    if next_status == "upcoming" and not body.force_overlap:
        await _ensure_available(
            db,
            user_id=user.id,
            start_at=next_start,
            end_at=next_end,
            exclude_id=schedule.id,
        )
    for field in body.model_fields_set - {"force_overlap"}:
        setattr(schedule, field, getattr(body, field))
    await db.commit()
    await db.refresh(schedule)
    return _success(
        request, await _schedule_with_relations(db, user_id=user.id, schedule_id=schedule.id)
    )


@router.delete("/{schedule_id}")
async def delete_schedule(
    schedule_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    schedule = await _owned_schedule(db, user_id=user.id, schedule_id=schedule_id, lock=True)
    await db.delete(schedule)
    await db.commit()
    return _success(request, {"deleted": True})
