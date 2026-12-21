"""Search personal titles only. Neither query strings nor source content go to a model."""

from datetime import UTC, datetime
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, case, cast, func, literal, or_, select, union_all

from app.api.v1.auth import CurrentUser, Database
from app.core.responses import success_response
from app.models import (
    InterviewSchedule,
    JobDescription,
    KnowledgeEdge,
    KnowledgeState,
    LibraryDocument,
    MemoryObservation,
    Resume,
)
from app.services.memory_engine.current import current_observations

router = APIRouter()

_PATHS = {
    "resume": "/resumes/",
    "job": "/jobs?job_id=",
    "document": "/library?document_id=",
    "schedule": "/schedule?event_id=",
    "topic": "/dashboard?topic=",
}


class SearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00]+$")


def _visible_topics(user_id: UUID):
    # Respect removal of the last source before asynchronous recomputation.
    projected = select(KnowledgeEdge.id).where(
        KnowledgeEdge.user_id == user_id,
        KnowledgeEdge.edge_type == "contains",
        KnowledgeEdge.target_key == KnowledgeState.topic_key,
    )
    active = (
        current_observations(user_id, datetime.now(UTC))
        .with_only_columns(MemoryObservation.topic_key)
        .where(MemoryObservation.observer_version != "demo-v1")
    )
    return or_(~projected.exists(), KnowledgeState.topic_key.in_(active))


def _matches(user_id: UUID, text: str):
    def branch(kind, model, title, subtitle, *filters, key=None):
        key = model.id if key is None else key
        priority = case(
            (func.lower(title) == text.lower(), 0),
            (title.istartswith(text, autoescape=True), 1),
            else_=2,
        )
        return (
            select(
                literal(kind).label("kind"),
                cast(key, String).label("key"),
                title.label("title"),
                subtitle.label("subtitle"),
                priority.label("priority"),
                model.updated_at.label("modified"),
            )
            .where(model.user_id == user_id, title.icontains(text, autoescape=True), *filters)
            .order_by(priority, model.updated_at.desc(), key)
            .limit(4)
        )

    doc, job, topic, event = LibraryDocument, JobDescription, KnowledgeState, InterviewSchedule
    return union_all(
        branch("resume", Resume, Resume.title, case((Resume.is_primary, "主简历"), else_="简历")),
        branch("job", job, job.company + " · " + job.title, func.coalesce(job.city, "")),
        branch(
            "document",
            doc,
            doc.title,
            doc.file_type,
            doc.visibility == "private",
            doc.parse_status.in_(("indexed", "completed")),
        ),
        branch(
            "schedule",
            event,
            event.title,
            func.to_char(func.timezone("Asia/Shanghai", event.start_at), "MM-DD HH24:MI")
            + " 北京时间",
        ),
        branch(
            "topic",
            topic,
            topic.topic_label,
            topic.domain_group,
            _visible_topics(user_id),
            key=topic.topic_key,
        ),
    ).subquery()


@router.post("")
async def search(body: SearchBody, request: Request, user: CurrentUser, db: Database):
    hits = _matches(user.id, body.query)
    rows = await db.execute(
        select(hits)
        .order_by(hits.c.priority, hits.c.modified.desc(), hits.c.kind, hits.c.key)
        .limit(12)
    )
    return success_response(
        {
            "items": [
                {
                    "kind": row.kind,
                    "title": row.title,
                    "subtitle": row.subtitle,
                    "href": _PATHS[row.kind] + quote(row.key, safe=""),
                }
                for row in rows
            ]
        },
        request_id=request.state.request_id,
    )
