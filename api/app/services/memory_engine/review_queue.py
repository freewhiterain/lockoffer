"""Build a read-only practice queue from the latest gated knowledge states."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, InterviewSchedule, JobDescription, KnowledgeState
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.application_board import ACTIVE_APPLICATION_STAGES
from app.services.job_intake import requirement_topics
from app.services.memory_engine.current import current_states
from app.services.memory_engine.taxonomy import TAXONOMY

# These weights only order practice suggestions. They never update ability scores.
_PRIORITIES = {
    "gap": (60, "多日作答显示有待补强"),
    "at_risk": (40, "掌握程度仍不稳定，建议跨天复测"),
    "unassessed": (20, "直接作答证据不足，补测后再判断"),
    "proficient": (10, "已掌握，间隔复习以巩固记忆"),
    "mastered": (5, "已熟练，定期复测保持手感"),
}


async def _upcoming_matches(
    db: AsyncSession, user_id: UUID, now: datetime
) -> dict[str, InterviewSchedule]:
    rows = await db.execute(
        select(InterviewSchedule, JobDescription.parsed_requirements)
        .join(Application, Application.id == InterviewSchedule.application_id)
        .join(JobDescription, JobDescription.id == Application.job_id)
        .where(
            InterviewSchedule.user_id == user_id,
            Application.user_id == user_id,
            Application.stage.in_(ACTIVE_APPLICATION_STAGES),
            JobDescription.user_id == user_id,
            InterviewSchedule.event_type == "interview",
            InterviewSchedule.status == "upcoming",
            InterviewSchedule.start_at > now,
            InterviewSchedule.start_at <= now + timedelta(days=7),
        )
        .order_by(InterviewSchedule.start_at, InterviewSchedule.id)
    )
    nearest: dict[str, InterviewSchedule] = {}
    for schedule, requirements in rows:
        for requirement in requirements:
            if not isinstance(requirement, dict):
                continue
            for topic in requirement_topics(requirement):
                nearest.setdefault(topic.topic_key, schedule)
    return nearest


def _review_item(
    state: KnowledgeState, schedule: InterviewSchedule | None, now: datetime
) -> dict[str, Any]:
    assert state.last_assessed_at is not None
    priority, reason = _PRIORITIES[state.status]
    if state.status in {"proficient", "mastered"} and not state.spans_multiple_days:
        reason = "当日有低于 75 分的作答，建议次日复习"
    reasons = [reason]
    # Older projections do not set a review date. Allow one day for another
    # independent assessment and three for an already repeated risk.
    interval = 3 if state.status == "at_risk" and state.spans_multiple_days else 1
    review_at = state.next_review_at or state.last_assessed_at + timedelta(days=interval)
    if schedule:
        imminent = schedule.start_at <= now + timedelta(hours=48)
        priority += 25 if imminent else 10
        reasons.append("48 小时内面试的岗位要求" if imminent else "一周内面试的岗位要求")
        # Bring a matched topic forward, but avoid immediately asking the user
        # to repeat an answer they just supplied during an interview sprint.
        deadline = max(
            state.last_assessed_at + timedelta(hours=1), schedule.start_at - timedelta(days=1)
        )
        review_at = min(review_at, deadline)
    if review_at <= now:
        priority += 15
        reasons.append("已到复习时间")

    practice = InterviewSessionCreateBody(
        focus_topic_keys=[state.topic_key],
        total_questions=1,
        interview_type="hr" if TAXONOMY[state.topic_key].role_category == "behavior" else "tech_1",
        application_id=schedule.application_id if schedule else None,
        days_until_interview=(schedule.start_at - now).days if schedule else None,
    )
    return {
        "topic_key": state.topic_key,
        "topic_label": state.topic_label,
        "status": state.status,
        "mastery_score": state.mastery_score,
        "priority": priority,
        "reasons": reasons,
        "direct_evidence_weight_180d": state.direct_question_count_180d,
        "last_assessed_at": state.last_assessed_at,
        "review_at": review_at,
        "due": review_at <= now,
        "interview_at": schedule.start_at if schedule else None,
        "practice": practice.model_dump(mode="json", exclude_none=True),
    }


async def ranked_reviews(
    db: AsyncSession,
    *,
    user_id: UUID,
    now: datetime,
    statuses: set[str] | None = None,
    states: list[KnowledgeState] | None = None,
) -> list[dict[str, Any]]:
    if states is None:
        states = await current_states(db, user_id=user_id, as_of=now)
    cutoff = now - timedelta(days=180)
    states = [
        state
        for state in states
        if state.user_id == user_id
        and state.topic_key in TAXONOMY
        and state.status in _PRIORITIES
        and (statuses is None or state.status in statuses)
        and state.direct_question_count_180d > 0
        and state.last_assessed_at is not None
        and cutoff <= state.last_assessed_at <= now
        and (state.status not in {"proficient", "mastered"} or state.next_review_at is not None)
    ]
    matches = await _upcoming_matches(db, user_id, now) if states else {}
    items = [_review_item(state, matches.get(state.topic_key), now) for state in states]
    items.sort(key=lambda i: (not i["due"], -i["priority"], i["review_at"], i["topic_key"]))
    return items


async def build_review_queue(
    db: AsyncSession,
    *,
    user_id: UUID,
    limit: int,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    items = await ranked_reviews(db, user_id=user_id, now=as_of or datetime.now(UTC))
    return {
        "total": len(items),
        "due_count": sum(item["due"] for item in items),
        "items": items[:limit],
    }
