from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import CurrentUser
from app.core.database import get_db_session
from app.core.responses import APIError, success_response
from app.models import (
    Application,
    InterviewSession,
    KnowledgeEdge,
    KnowledgeState,
    LibraryDocument,
    MemoryIssue,
    MemoryObservation,
    MemorySource,
    Resume,
)
from app.services.application_board import board_metrics, upcoming_interviews
from app.services.memory_engine.corrections import public_evidence_ids
from app.services.memory_engine.current import current_observations, current_states
from app.services.memory_engine.gate import STATUS_LABELS

router = APIRouter()
Database = Annotated[AsyncSession, Depends(get_db_session)]


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _state_payload(state: KnowledgeState) -> dict[str, Any]:
    return {
        "topic_key": state.topic_key,
        "topic_label": state.topic_label,
        "domain_group": state.domain_group,
        "status": state.status,
        "mastery_score": state.mastery_score,
        "confidence": round(1.0 / (1.0 + max(state.variance, 0.0)), 3),
        "prob_below_threshold": state.prob_below_threshold,
        "last_assessed_at": state.last_assessed_at,
        "next_review_at": state.next_review_at,
    }


async def _next_interview(db: AsyncSession, user_id: UUID, now: datetime):
    upcoming = upcoming_interviews(user_id=user_id, now=now).subquery()
    count = func.count().filter(upcoming.c.start_at <= now + timedelta(days=7)).over()
    query = (
        select(upcoming, count.label("week_count"))
        # On a time tie, prefer the interview with an actionable sprint link.
        .order_by(upcoming.c.start_at, upcoming.c.application_id.is_(None), upcoming.c.event_id)
        .limit(1)
    )
    return (await db.execute(query)).first()


def _countdown(minutes_left: int) -> str:
    hours, minutes = divmod(minutes_left, 60)
    if not hours:
        return f"{minutes} 分钟"
    return f"{hours} 小时 {minutes} 分钟" if minutes else f"{hours} 小时"


@router.get("/overview")
async def get_overview(request: Request, user: CurrentUser, db: Database) -> dict[str, Any]:
    now = datetime.now(UTC)
    states = await current_states(db, user_id=user.id, as_of=now)
    issue_count = int(
        await db.scalar(
            select(func.count(MemoryIssue.id)).where(
                MemoryIssue.user_id == user.id,
                MemoryIssue.status.in_(("open", "recurred")),
            )
        )
        or 0
    )

    nearest_schedule = await _next_interview(db, user.id, now)
    urgent_interview = None
    schedule_summary = "暂无面试安排 · 查看日程"
    schedule_href = "/schedule"
    if nearest_schedule is not None:
        minutes_left = math.ceil((nearest_schedule.start_at - now) / timedelta(minutes=1))
        hours_left = math.ceil(minutes_left / 60)
        application_id = nearest_schedule.application_id
        label = nearest_schedule.company or nearest_schedule.title
        schedule_href = f"/schedule?event_id={nearest_schedule.event_id}"
        schedule_summary = (
            f"{_countdown(minutes_left)}后 · {label} · 未来 7 天共 {nearest_schedule.week_count} 场"
        )
        if hours_left <= 72:
            urgent_interview = {
                "event_id": str(nearest_schedule.event_id),
                "start_at": nearest_schedule.start_at,
                "application_id": str(application_id) if application_id else None,
                "company": nearest_schedule.company,
                "title": nearest_schedule.title,
                "hours_left": hours_left,
                "minutes_left": minutes_left,
                "sprint_href": f"/sprint/{application_id}" if application_id else schedule_href,
            }

    completed = (
        InterviewSession.user_id == user.id,
        InterviewSession.status == "completed",
        InterviewSession.report_json["is_demo"].as_boolean().is_not(True),
    )
    sessions = list(
        (
            await db.scalars(
                select(InterviewSession)
                .where(*completed)
                .order_by(
                    desc(
                        func.coalesce(InterviewSession.completed_at, InterviewSession.created_at)
                    ).nullslast(),
                    InterviewSession.id.desc(),
                )
                .limit(5)
            )
        ).all()
    )
    timeline = [
        {
            "id": str(session.id),
            "occurred_at": session.completed_at or session.created_at,
            "kind": session.source_kind,
            "title": (
                f"模拟面试 · {session.total_score} 分"
                if session.is_mock and session.total_score is not None
                else "面试复盘已完成"
            ),
            "detail": "查看本场回答、得分与改进建议。",
            "href": f"/interviews/{session.id}/report",
        }
        for session in sessions
    ]

    resume_count, primary_title = (
        await db.execute(
            select(
                func.count(Resume.id), func.max(Resume.title).filter(Resume.is_primary.is_(True))
            ).where(Resume.user_id == user.id)
        )
    ).one()
    stages = await db.scalars(select(Application.stage).where(Application.user_id == user.id))
    metrics = board_metrics(list(stages))
    completed_sessions = int(
        await db.scalar(select(func.count(InterviewSession.id)).where(*completed)) or 0
    )
    documents_count = int(
        await db.scalar(
            select(func.count(LibraryDocument.id)).where(
                LibraryDocument.user_id == user.id,
                LibraryDocument.parse_status.in_(["completed", "indexed"]),
            )
        )
        or 0
    )
    latest_score = await db.scalar(
        select(InterviewSession.total_score)
        .where(
            *completed,
            InterviewSession.total_score.is_not(None),
        )
        .order_by(
            desc(
                func.coalesce(InterviewSession.completed_at, InterviewSession.created_at)
            ).nullslast(),
            InterviewSession.id.desc(),
        )
        .limit(1)
    )
    if latest_score is None and sessions:
        latest_score = sessions[0].total_score
    interview_summary = f"已练 {completed_sessions} 场"
    if latest_score is not None:
        interview_summary += f" · 上一场 {latest_score} 分"
    primary_label = f"主简历 {primary_title}" if primary_title else "未设置主简历"
    resume_summary = (
        f"{resume_count} 份版本 · {primary_label}" if resume_count else "暂无简历 · 创建第一份"
    )
    library_summary = (
        f"已索引 {documents_count} 份资料" if documents_count else "暂无资料 · 添加复习材料"
    )
    quick_cards = {
        "schedule": {
            "label": "面试日程",
            "summary": schedule_summary,
            "href": schedule_href,
        },
        "interviews": {
            "label": "模拟面试",
            "summary": interview_summary,
            "href": "/interviews",
        },
        "resumes": {"label": "我的简历", "summary": resume_summary, "href": "/resumes"},
        "board": {
            "label": "投递看板",
            "summary": f"进行中 {metrics['active']} · 进入面试 {metrics['interviewed']}",
            "href": "/board",
        },
        "library": {"label": "资料库", "summary": library_summary, "href": "/library"},
    }

    if states:
        priority_state = next(
            (state for state in states if state.status in {"gap", "at_risk"}),
            max(states, key=lambda item: item.mastery_score),
        )
        status_label = STATUS_LABELS.get(priority_state.status, "待评估")
        open_gap_count = sum(state.status in {"gap", "at_risk"} for state in states)
        headline = {
            "title": (
                f"{priority_state.topic_label}目前{status_label}"
                f"（{priority_state.mastery_score} 分）"
            ),
            "subtitle": f"还有 {open_gap_count} 个高频缺口待补强",
            "primary_cta": {
                "label": f"专项练习 {priority_state.topic_label}",
                "href": f"/interviews?focus={priority_state.topic_key}",
            },
            "secondary_cta": {
                "label": "查看最近复盘" if sessions else "查看能力图谱",
                "href": timeline[0]["href"] if timeline else "/dashboard",
            },
        }
    else:
        headline = {
            "title": "从一次真实经历开始，搭建你的能力图谱",
            "subtitle": "完善简历或完成一次模拟面试，让每份证据都沉淀为成长记录。",
            "primary_cta": {"label": "开始模拟面试", "href": "/interviews"},
            "secondary_cta": {"label": "完善简历", "href": "/resumes"},
        }

    return _success(
        request,
        {
            "headline": headline,
            "urgent_interview": urgent_interview,
            "timeline": timeline,
            "quick_cards": quick_cards,
            "open_issues_count": issue_count,
        },
    )


@router.get("/graph")
async def get_graph(request: Request, user: CurrentUser, db: Database) -> dict[str, Any]:
    states = await current_states(db, user_id=user.id, as_of=datetime.now(UTC))
    nodes = [
        {
            "id": state.topic_key,
            "type": "knowledge",
            "position": {"x": 0, "y": 0},
            "data": {
                "topic_key": state.topic_key,
                "label": state.topic_label,
                "domain_group": state.domain_group,
                "status": state.status,
                "score": state.mastery_score,
                "confidence": round(1.0 / (1.0 + max(state.variance, 0.0)), 3),
            },
        }
        for state in states
    ]
    topic_keys = {state.topic_key for state in states}
    edges = [
        {
            "id": f"{edge.source_key}:{edge.edge_type}:{edge.target_key}",
            "source": edge.source_key,
            "target": edge.target_key,
            "type": edge.edge_type,
            "data": {"weight": edge.weight},
        }
        for edge in (
            await db.scalars(select(KnowledgeEdge).where(KnowledgeEdge.user_id == user.id))
        ).all()
        if edge.source_key in topic_keys and edge.target_key in topic_keys
    ]
    counts = dict.fromkeys(STATUS_LABELS, 0)
    for state in states:
        if state.status in counts:
            counts[state.status] += 1
    return _success(
        request,
        {
            "nodes": nodes,
            "edges": edges,
            "summary": {"total": len(states), **counts},
        },
    )


@router.get("/graph/node/{topic_key}")
async def get_graph_node(
    topic_key: str,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    states = await current_states(db, user_id=user.id, as_of=now)
    state = next((item for item in states if item.topic_key == topic_key), None)
    if state is None:
        raise APIError(404, 40401, "能力节点不存在")

    issues = list(
        (
            await db.scalars(
                select(MemoryIssue)
                .where(
                    MemoryIssue.user_id == user.id,
                    MemoryIssue.topic_key == topic_key,
                    MemoryIssue.status.in_(("open", "recurred")),
                )
                .order_by(desc(MemoryIssue.updated_at))
            )
        ).all()
    )
    evidence = current_observations(user.id, now).where(MemoryObservation.topic_key == topic_key)
    observation_rows = (
        await db.execute(
            evidence.with_only_columns(
                MemoryObservation, MemorySource.reliability, MemorySource.source_type
            )
            .order_by(
                MemoryObservation.observed_at.desc(),
                MemoryObservation.source_id,
                MemoryObservation.source_order.desc().nulls_last(),
                MemoryObservation.id,
            )
            .limit(20)
        )
    ).all()
    recent_observations = [
        {
            "id": str(observation.id),
            "quote": observation.quote,
            "observation_type": observation.observation_type,
            "score": observation.score_normalized,
            "reliability": reliability,
            "source_type": source_type,
            "observed_at": observation.observed_at,
        }
        for observation, reliability, source_type in observation_rows[:5]
    ]
    score_history = [
        {"observed_at": observation.observed_at, "score": observation.score_normalized}
        for observation, _, _ in reversed(observation_rows)
        if observation.score_normalized is not None
    ]
    resume_ids = evidence.with_only_columns(MemorySource.ref_id).where(
        MemorySource.source_type == "resume_claim"
    )
    related_resumes = (
        await db.execute(
            select(Resume.id, Resume.title, Resume.version)
            .where(Resume.user_id == user.id, Resume.id.in_(resume_ids))
            .order_by(Resume.title)
        )
    ).all()
    return _success(
        request,
        {
            "state": _state_payload(state),
            "issues": [
                {
                    "issue_key": issue.issue_key,
                    "type": issue.issue_type,
                    "title": issue.title,
                    "severity": issue.severity,
                    "status": issue.status,
                    "evidence_ids": public_evidence_ids(issue.evidence_ids),
                }
                for issue in issues
            ],
            "recent_observations": recent_observations,
            "score_history": score_history,
            "related_resumes": [
                {"id": str(resume.id), "title": resume.title, "version": resume.version}
                for resume in related_resumes
            ],
        },
    )
