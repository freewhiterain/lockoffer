from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import success_response
from app.services.memory_engine.review_queue import build_review_queue

router = APIRouter()


@router.get("/review-queue")
async def review_queue(
    request: Request,
    user: CurrentUser,
    db: Database,
    limit: Annotated[int, Query(ge=1, le=50)] = 6,
) -> dict[str, Any]:
    """优先返回已到期的复习建议。每项的 practice 可直接提交至 POST /interviews/sessions。"""
    data = await build_review_queue(db, user_id=user.id, limit=limit)
    return success_response(data, request_id=request.state.request_id)
