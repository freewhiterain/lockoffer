from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request
from sqlalchemy import select

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import APIError, success_response
from app.models import MemoryIssue, MemorySource
from app.schemas.memory import MemoryIssuePatchBody, MemoryIssueResponse, MemorySourceResponse
from app.services.memory_engine.corrections import (
    extract_correction_note,
    public_evidence_ids,
    replace_correction_note,
)
from app.services.memory_recalculation import request_memory_recalculation

router = APIRouter()
IssueStatus = Literal["open", "recurred", "resolved", "dismissed"]


def _issue_response(issue: MemoryIssue) -> dict:
    return MemoryIssueResponse(
        id=issue.id,
        issue_key=issue.issue_key,
        issue_type=issue.issue_type,
        topic_key=issue.topic_key,
        title=issue.title,
        evidence_ids=public_evidence_ids(issue.evidence_ids),
        severity=issue.severity,
        status=issue.status,
        correction_note=extract_correction_note(issue.evidence_ids),
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    ).model_dump(mode="json")


def _source_response(source: MemorySource) -> dict:
    return MemorySourceResponse(
        id=source.id,
        source_type=source.source_type,
        ref_id=source.ref_id,
        version=source.version,
        reliability=source.reliability,
        occurred_at=source.occurred_at,
        is_superseded=source.is_superseded,
        content_preview=source.content_text[:240],
    ).model_dump(mode="json")


@router.get("/issues")
async def list_memory_issues(
    request: Request,
    user: CurrentUser,
    db: Database,
    status: IssueStatus | None = None,
) -> dict:
    statement = select(MemoryIssue).where(MemoryIssue.user_id == user.id)
    if status is not None:
        statement = statement.where(MemoryIssue.status == status)
    rows = list((await db.scalars(statement.order_by(MemoryIssue.updated_at.desc()))).all())
    return success_response(
        [_issue_response(issue) for issue in rows],
        request_id=request.state.request_id,
    )


@router.patch("/issues/{issue_id}")
async def patch_memory_issue(
    issue_id: UUID,
    body: MemoryIssuePatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict:
    issue = await db.scalar(
        select(MemoryIssue)
        .where(MemoryIssue.id == issue_id, MemoryIssue.user_id == user.id)
        .with_for_update()
    )
    if issue is None:
        raise APIError(404, 40401, "记忆问题不存在")
    if body.status is not None:
        issue.status = body.status
    if body.correction_note is not None:
        issue.evidence_ids = replace_correction_note(
            issue.evidence_ids,
            body.correction_note,
        )
    await db.commit()
    await db.refresh(issue)
    return success_response(_issue_response(issue), request_id=request.state.request_id)


@router.get("/sources")
async def list_memory_sources(
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict:
    rows = list(
        (
            await db.scalars(
                select(MemorySource)
                .where(MemorySource.user_id == user.id)
                .order_by(MemorySource.occurred_at.desc(), MemorySource.version.desc())
            )
        ).all()
    )
    return success_response(
        [_source_response(source) for source in rows],
        request_id=request.state.request_id,
    )


@router.delete("/sources/{source_id}")
async def delete_memory_source(
    source_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict:
    source = await db.scalar(
        select(MemorySource).where(
            MemorySource.id == source_id,
            MemorySource.user_id == user.id,
        )
    )
    if source is None:
        raise APIError(404, 40401, "记忆来源不存在")
    await db.delete(source)
    await db.flush()
    job = await request_memory_recalculation(
        db,
        user.id,
        background_tasks=background_tasks,
    )
    await db.commit()
    return success_response(
        {"deleted": True, "job_id": str(job.id)},
        request_id=request.state.request_id,
    )


@router.post("/recompute", status_code=202)
async def enqueue_memory_recompute(
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict:
    job = await request_memory_recalculation(
        db,
        user.id,
        background_tasks=background_tasks,
    )
    await db.commit()
    return success_response(
        {"job_id": str(job.id), "status": job.status, "progress": job.progress},
        request_id=request.state.request_id,
    )
