from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import success_response
from app.schemas.sprint import SprintPackResponse
from app.services.interview_engine.sprint import generate_sprint_pack, get_sprint_pack

router = APIRouter()


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _serialize(pack) -> dict[str, Any]:
    return SprintPackResponse(
        id=pack.id,
        application_id=pack.application_id,
        content=pack.content_json,
        created_at=pack.created_at,
        updated_at=pack.updated_at,
    ).model_dump(mode="json")


@router.post("/{application_id}/generate")
async def create_sprint_pack(
    application_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    pack = await generate_sprint_pack(db, application_id=application_id, user_id=user.id)
    result = _serialize(pack)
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
    return _success(request, _serialize(pack))
