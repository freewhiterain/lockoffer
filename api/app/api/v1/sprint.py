from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import success_response
from app.models import SprintPack
from app.schemas.sprint import SprintPackResponse
from app.services.interview_engine.schedule import time_until_interview
from app.services.interview_engine.sprint import generate_sprint_pack, get_sprint_pack
from app.services.interview_engine.sprint_time import sprint_timing

router = APIRouter()


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


async def _serialize(db: Database, pack: SprintPack) -> dict[str, Any]:
    response = SprintPackResponse(
        id=pack.id,
        application_id=pack.application_id,
        content=pack.content_json,
        created_at=pack.created_at,
        updated_at=pack.updated_at,
    )
    now = datetime.now(UTC)
    remaining = await time_until_interview(
        db, user_id=pack.user_id, application_id=pack.application_id, now=now
    )
    timing = sprint_timing(response.content, now=now, remaining=remaining)
    data = response.model_dump(mode="json")
    data["content"].update(timing.model_dump(mode="json"))
    return data


@router.post("/{application_id}/generate")
async def create_sprint_pack(
    application_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    pack = await generate_sprint_pack(db, application_id=application_id, user_id=user.id)
    result = await _serialize(db, pack)
    await db.commit()
    return _success(request, result)


@router.get("/{application_id}")
async def read_sprint_pack(
    application_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    pack = await get_sprint_pack(db, application_id=application_id, user_id=user.id)
    return _success(request, await _serialize(db, pack))
