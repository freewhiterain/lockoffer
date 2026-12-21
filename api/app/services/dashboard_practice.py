"""Present the review queue and the user's completed practice on the dashboard."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models import InterviewSession
from app.services.memory_engine.current import current_states
from app.services.memory_engine.gate import STATUS_LABELS
from app.services.memory_engine.review_queue import ranked_reviews
from app.services.memory_engine.taxonomy import TAXONOMY


async def practice_headline(
    db: AsyncSession, *, user_id: UUID, now: datetime, latest_report: str | None
) -> dict[str, Any]:
    states = await current_states(db, user_id=user_id, as_of=now)
    reviews = await ranked_reviews(db, user_id=user_id, now=now, states=states)
    by_key = {state.topic_key: state for state in states}
    if reviews:
        selected = [by_key[item["topic_key"]] for item in reviews[:3]]
        subtitle = " · ".join(reviews[0]["reasons"])
    else:
        # Older graph entries may predate the review schedule. Only offer topics
        # that the interview engine can still use, without calling them overdue.
        selected = sorted(
            (s for s in states if s.topic_key in TAXONOMY and s.status in STATUS_LABELS),
            key=lambda s: (s.status not in {"gap", "at_risk"}, s.mastery_score, s.topic_key),
        )[:3]
        subtitle = "选一道题练习，看看能否讲清思路和取舍。"

    if not selected:
        return {
            "title": "从一次真实经历开始，搭建你的能力图谱",
            "subtitle": "完善简历或完成一次模拟面试，让每份证据都沉淀为成长记录。",
            "primary_cta": {"label": "开始模拟面试", "href": "/interviews"},
            "secondary_cta": {"label": "完善简历", "href": "/resumes"},
            "practice_topics": [],
        }
    topics = [
        {
            "topic_key": state.topic_key,
            "topic_label": state.topic_label,
            "status": state.status,
            "mastery_score": state.mastery_score,
            "href": f"/interviews?focus={state.topic_key}",
        }
        for state in selected
    ]
    first = selected[0]
    return {
        "title": (
            f"{first.topic_label}目前{STATUS_LABELS[first.status]}（{first.mastery_score} 分）"
        ),
        "subtitle": subtitle,
        "primary_cta": {"label": f"专项练习 {first.topic_label}", "href": topics[0]["href"]},
        "secondary_cta": {
            "label": "查看最近复盘" if latest_report else "查看能力图谱",
            "href": latest_report or "/dashboard",
        },
        "practice_topics": topics,
    }


def _timeline_item(
    session: InterviewSession, unanswered: bool | None, provisional: bool | None
) -> dict[str, Any]:
    title = "录音复盘已完成"
    detail = "查看本场回答、得分与改进建议。"
    if session.is_mock:
        title = "模拟面试"
        if unanswered:
            title += " · 未作答"
            detail = "查看本场题目，选择一道题重新练习。"
        elif session.total_score is not None:
            title += f" · {'估分 ' if provisional else ''}{session.total_score} 分"
    return {
        "id": str(session.id),
        "occurred_at": session.completed_at or session.created_at,
        "kind": session.source_kind,
        "title": title,
        "detail": detail,
        "href": f"/interviews/{session.id}/report",
    }


async def practice_history(db: AsyncSession, *, user_id: UUID) -> tuple[list[dict[str, Any]], str]:
    row = InterviewSession
    completed = (
        row.user_id == user_id,
        row.status == "completed",
        row.report_json["is_demo"].as_boolean().is_not(True),
        row.blueprint_json["demo_transcript"].as_boolean().is_not(True),
    )
    recent_first = (
        func.coalesce(row.completed_at, row.created_at).desc().nulls_last(),
        row.id.desc(),
    )
    unanswered = row.report_json["answered_count"].as_integer() == 0
    provisional = row.report_json["has_provisional_grades"].as_boolean()
    history = (
        select(row, unanswered, provisional)
        .options(
            load_only(row.id, row.created_at, row.completed_at, row.session_kind, row.total_score)
        )
        .where(*completed)
        .order_by(*recent_first)
        .limit(5)
    )
    timeline = [_timeline_item(*item) for item in await db.execute(history)]

    # Count every completed mock with an attempt, even when the timeline only
    # shows recordings. Legacy reports have no answered_count and remain valid.
    practice = (
        select(func.count().over().label("total"), row.total_score, provisional.label("estimated"))
        .where(
            *completed, row.session_kind.in_(("mock", "mock_interview")), unanswered.is_not(True)
        )
        .order_by(*recent_first)
        .limit(1)
    )
    latest = (await db.execute(practice)).first()
    summary = f"已练 {latest.total if latest else 0} 场"
    if latest and latest.total_score is not None:
        summary += f" · 上一场{'估分' if latest.estimated else ''} {latest.total_score} 分"
    return timeline, summary
