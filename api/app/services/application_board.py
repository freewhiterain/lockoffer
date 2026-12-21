"""Read a single application or the whole board with the same owner-scoped projection."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, InterviewSchedule, JobDescription, Resume, ResumeRevision

# Older boards may have duplicate positions. Preserve their display order on moves and deletes.
CARD_ORDER = (Application.position_order, Application.created_at, Application.id)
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
INTERVIEW_STAGES = {"interview_1", "interview_2", "interview_3", "hr"}
_CLOSED_STAGES = {"offer", "rejected", "archived"}
_KNOWN_STAGES = {stage for column in _STAGE_COLUMNS for stage in column["stages"]}
# SQL consumers see the legacy value before display_stage normalizes it.
ACTIVE_APPLICATION_STAGES = (_KNOWN_STAGES - _CLOSED_STAGES) | {"resume_screen"}


def display_stage(stage: str) -> str:
    """Keep legacy screening applications visible without modifying stored records."""
    if stage == "resume_screen":
        return "screening"
    return stage if stage in _KNOWN_STAGES else "archived"


def upcoming_interviews(*, user_id: UUID, now: datetime):
    """Keep standalone interviews, but never use a closed application as a reminder."""
    schedule = InterviewSchedule
    return (
        select(
            schedule.id.label("event_id"),
            schedule.application_id,
            schedule.start_at,
            schedule.title,
            JobDescription.company,
        )
        .outerjoin(Application, Application.id == schedule.application_id)
        .outerjoin(JobDescription, JobDescription.id == Application.job_id)
        .where(
            schedule.user_id == user_id,
            schedule.event_type == "interview",
            schedule.status == "upcoming",
            schedule.start_at > now,
            or_(
                schedule.application_id.is_(None),
                and_(
                    Application.user_id == user_id,
                    Application.stage.in_(ACTIVE_APPLICATION_STAGES),
                    JobDescription.user_id == user_id,
                ),
            ),
        )
    )


async def load_cards(
    db: AsyncSession, *, user_id: UUID, application_id: UUID | None = None
) -> list[dict[str, Any]]:
    schedule = InterviewSchedule
    upcoming = (
        upcoming_interviews(user_id=user_id, now=datetime.now(UTC))
        .with_only_columns(
            schedule.application_id,
            schedule.start_at.label("next_interview_at"),
            schedule.id.label("next_interview_id"),
            func.row_number()
            .over(
                partition_by=schedule.application_id,
                order_by=(schedule.start_at, schedule.id),
            )
            .label("position"),
        )
        .where(schedule.application_id.is_not(None))
    )
    if application_id is not None:
        upcoming = upcoming.where(schedule.application_id == application_id)
    interviews = upcoming.subquery()
    query = (
        select(
            Application.id,
            Application.job_id,
            JobDescription.company,
            JobDescription.title,
            JobDescription.role_category,
            JobDescription.employment_type,
            Application.stage,
            Application.position_order,
            Resume.id.label("resume_id"),
            ResumeRevision.id.label("resume_revision_id"),
            case(
                (ResumeRevision.id.is_(None), Resume.title),
                else_=func.coalesce(ResumeRevision.content_json["title"].astext, "历史简历"),
            ).label("resume_title"),
            ResumeRevision.version.label("resume_version"),
            Resume.version.label("latest_resume_version"),
            Application.deadline_at,
            interviews.c.next_interview_at,
            interviews.c.next_interview_id,
            Application.notes,
        )
        .select_from(Application)
        .join(
            JobDescription,
            (JobDescription.id == Application.job_id) & (JobDescription.user_id == user_id),
        )
        .outerjoin(Resume, (Resume.id == Application.resume_id) & (Resume.user_id == user_id))
        .outerjoin(
            ResumeRevision,
            (ResumeRevision.id == Application.resume_revision_id)
            & (ResumeRevision.resume_id == Resume.id),
        )
        .outerjoin(
            interviews,
            and_(interviews.c.application_id == Application.id, interviews.c.position == 1),
        )
        .where(Application.user_id == user_id)
    )
    if application_id is not None:
        query = query.where(Application.id == application_id)
    else:
        query = query.order_by(Application.stage, *CARD_ORDER)
    return [
        {**row, "stage": display_stage(row["stage"])}
        for row in (await db.execute(query)).mappings()
    ]


def board_metrics(stages: list[str]) -> dict[str, int | float]:
    stages = [display_stage(stage) for stage in stages]
    total = len(stages)
    offers = stages.count("offer")
    interviewed = sum(stage in INTERVIEW_STAGES for stage in stages) + offers
    return {
        "total": total,
        "active": sum(stage in ACTIVE_APPLICATION_STAGES for stage in stages),
        "interviewed": interviewed,
        "offers": offers,
        "interview_rate": round(interviewed * 100 / total, 1) if total else 0.0,
    }


def board_data(items: list[dict[str, Any]]) -> dict[str, Any]:
    by_stage: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        by_stage.setdefault(item["stage"], []).append(item)
    columns = [
        {
            "id": column["id"],
            "title": column["title"],
            "stages": list(column["stages"]),
            "items": [item for stage in column["stages"] for item in by_stage.get(stage, [])],
        }
        for column in _STAGE_COLUMNS
    ]
    return {"metrics": board_metrics([item["stage"] for item in items]), "columns": columns}
