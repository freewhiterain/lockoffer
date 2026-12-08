from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import AsyncJob
from app.schemas.memory import AsyncJobResponse

router = APIRouter()


@router.get("/{job_id}")
async def get_job_status(
    job_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict:
    job = await db.scalar(
        select(AsyncJob).where(AsyncJob.id == job_id, AsyncJob.user_id == user.id)
    )
    if job is None:
        raise APIError(404, 40401, "任务不存在")
    data = AsyncJobResponse(
        id=job.id,
        job_type=job.job_type,
        status=job.status,
        progress=job.progress,
        result=job.result,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
    ).model_dump(mode="json")
    return success_response(data, request_id=request.state.request_id)
