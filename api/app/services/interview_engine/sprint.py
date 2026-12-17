from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.core.responses import APIError
from app.models import (
    Application,
    InterviewSchedule,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeState,
    MemoryIssue,
    Resume,
    SprintPack,
    User,
)
from app.schemas.sprint import SprintPackContent
from app.services.interview_engine.blueprint import (
    clamp_difficulty,
    generate_questions,
    plan_blueprint,
)
from app.services.interview_engine.directions import resolve_direction
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic

_METRIC_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|倍|万|亿|千|ms|秒|QPS|TPS|并发|人|天|小时)",
    re.IGNORECASE,
)


async def _owned_application(db, *, application_id: UUID, user_id: UUID):
    application = await db.scalar(
        select(Application).where(
            Application.id == application_id,
            Application.user_id == user_id,
        )
    )
    if application is None:
        raise APIError(404, 40401, "投递记录不存在")
    job = await db.scalar(
        select(JobDescription).where(
            JobDescription.id == application.job_id,
            JobDescription.user_id == user_id,
        )
    )
    if job is None:
        raise APIError(404, 40401, "岗位 JD 不存在")
    resume_id = application.resume_id
    resume = (
        await db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id))
        if resume_id is not None
        else None
    )
    return application, job, resume


def _extract_resume_metrics(resume: Resume | None) -> list[str]:
    if resume is None:
        return []
    corpus = json.dumps(resume.content_json, ensure_ascii=False)
    found: list[str] = []
    seen: set[str] = set()
    for match in _METRIC_RE.finditer(corpus):
        metric = re.sub(r"\s+", "", match.group(0))
        if metric not in seen:
            seen.add(metric)
            found.append(metric)
        if len(found) == 20:
            break
    return found


async def _build_content(db, *, application, job, resume, user_id: UUID) -> SprintPackContent:
    now = datetime.now(UTC)
    next_interview = await db.scalar(
        select(InterviewSchedule.start_at)
        .where(
            InterviewSchedule.user_id == user_id,
            InterviewSchedule.application_id == application.id,
            InterviewSchedule.status == "upcoming",
            InterviewSchedule.event_type == "interview",
            InterviewSchedule.start_at >= now,
        )
        .order_by(InterviewSchedule.start_at)
        .limit(1)
    )
    hours_until = (
        max(0, int((next_interview - now).total_seconds() // 3600))
        if next_interview is not None
        else None
    )

    direction = resolve_direction(
        job_category=job.role_category,
        job_title=job.title,
        target_role=await db.scalar(select(User.target_role).where(User.id == user_id)),
    )
    required = {}
    for item in job.parsed_requirements:
        if not isinstance(item, dict):
            continue
        topic = normalize_topic(str(item.get("skill_tag", ""))) or normalize_topic(
            str(item.get("text", ""))
        )
        if topic and (topic.topic_key not in required or item.get("must_have")):
            required[topic.topic_key] = item
    relevant = set(required) | {
        key
        for key, topic in TAXONOMY.items()
        if topic.role_category in {direction.category, "behavior"}
    }
    states = list(
        (
            await db.scalars(
                select(KnowledgeState).where(
                    KnowledgeState.user_id == user_id,
                    KnowledgeState.topic_key.in_(relevant),
                    KnowledgeState.status.in_(("gap", "at_risk")),
                )
            )
        ).all()
    )
    issues = list(
        (
            await db.scalars(
                select(MemoryIssue).where(
                    MemoryIssue.user_id == user_id,
                    MemoryIssue.status.in_(("open", "recurred")),
                )
            )
        ).all()
    )
    issue_by_topic = {issue.topic_key: issue for issue in issues}
    ranked: dict[str, dict[str, Any]] = {}

    def add_topic(
        topic_key: str,
        *,
        priority: float,
        source: str,
        excerpt: str = "",
        weakness: str = "",
    ) -> None:
        topic = normalize_topic(topic_key)
        if topic is None:
            return
        current = ranked.get(topic.topic_key)
        if current is None or priority > current["priority"]:
            ranked[topic.topic_key] = {
                "topic_key": topic.topic_key,
                "topic_label": topic.topic_label,
                "domain_group": topic.domain_group,
                "quota_type": source,
                "priority": priority,
                "jd_excerpt": excerpt if source == "jd" else "",
                "previous_weakness": weakness,
                "difficulty_level": clamp_difficulty(
                    job.employment_type, requested=3, quota_type=source
                ),
                "resume_excerpt": "",
            }

    for state in states:
        issue = issue_by_topic.get(state.topic_key)
        add_topic(
            state.topic_key,
            priority=100 if state.status == "gap" else 80,
            source="memory",
            weakness=issue.title if issue else state.status,
        )

    recent_turns = list(
        (
            await db.scalars(
                select(InterviewTurn)
                .join(InterviewSession, InterviewTurn.session_id == InterviewSession.id)
                .where(
                    InterviewSession.user_id == user_id,
                    InterviewSession.application_id == application.id,
                    InterviewSession.status == "completed",
                    InterviewSession.report_json["is_demo"].as_boolean().is_not(True),
                    InterviewTurn.topic_key.in_(relevant),
                    InterviewTurn.answer_text.is_not(None),
                    InterviewTurn.evaluation_json["skipped"].as_boolean().is_not(True),
                    InterviewTurn.score.is_not(None),
                    InterviewTurn.score < 75,
                )
                .order_by(
                    InterviewSession.completed_at.desc().nullslast(), InterviewTurn.turn_index
                )
                .limit(20)
            )
        ).all()
    )
    for turn in recent_turns:
        add_topic(
            turn.topic_key,
            priority=60 + (75 - (turn.score or 0)) / 10,
            source="memory",
            weakness=f"最近面试得分 {turn.score}，建议换场景复测。",
        )

    for key, requirement in required.items():
        add_topic(
            key,
            priority=40 if requirement.get("must_have") else 20,
            source="jd",
            excerpt=str(requirement.get("text", ""))[:600],
        )
    if len(ranked) < 5:
        baseline = plan_blueprint(
            candidates={},
            role_category=direction.category,
            total_questions=5,
            focus_topic_keys=["beh.project_ownership"],
            days_until=2,
            employment_type=job.employment_type,
        )
        for slot in baseline.slots:
            add_topic(slot.topic_key, priority=2 if slot.is_focus else 1, source=slot.quota_type)

    winners = sorted(ranked.values(), key=lambda item: (-item["priority"], item["topic_key"]))[:5]
    slots = [{**candidate, "order": index} for index, candidate in enumerate(winners, start=1)]
    questions = await generate_questions(slots)
    question_by_topic = {question.topic_key: question for question in questions}
    top_questions = [
        {
            "topic_key": candidate["topic_key"],
            "topic_label": candidate["topic_label"],
            "question_text": question_by_topic[candidate["topic_key"]].question_text,
            "answer_skeleton": [
                "背景：用一两句话界定当时的业务目标和限制。",
                "行动：讲清你的判断、关键动作与方案取舍。",
                "验证：引用可核对的指标或故障现象；没有数据时明确标注待补证据。",
            ],
        }
        for candidate in winners
    ]

    rescue_cards = []
    for state in sorted(states, key=lambda item: (item.status != "gap", item.topic_key))[:12]:
        topic = TAXONOMY.get(state.topic_key)
        if topic is None:
            continue
        issue = issue_by_topic.get(state.topic_key)
        label = topic.topic_label
        rescue_cards.append(
            {
                "topic_key": state.topic_key,
                "topic_label": label,
                "status": state.status,
                "severity": (
                    issue.severity if issue else ("high" if state.status == "gap" else "medium")
                ),
                "tips": [
                    f"先用一句话说清 {label} 要解决的核心问题。",
                    "结合自己做过的场景，按决策、行动、边界组织回答。",
                    "用可核对的指标或现象验证；不确定的数字要明确说明待核实。",
                ],
            }
        )

    resume_metrics = _extract_resume_metrics(resume)
    reverse_questions = [
        f"{job.company} 的 {job.title} 团队目前最希望新同学在入职前三个月推动哪类结果？",
        f"{job.title} 团队当前最关注的可靠性或交付指标是什么，团队如何复盘它？",
        "这个岗位通常会与哪些团队协作，遇到方案分歧时如何形成决策？",
    ]
    return SprintPackContent.model_validate(
        {
            "application_id": application.id,
            "company": job.company,
            "job_title": job.title,
            "generated_at": now,
            "hours_until_interview": hours_until,
            "top_questions": top_questions,
            "rescue_cards": rescue_cards,
            "resume_metrics": resume_metrics,
            "reverse_questions": reverse_questions,
        }
    )


async def generate_sprint_pack(db, *, application_id: UUID, user_id: UUID) -> SprintPack:
    application, job, resume = await _owned_application(
        db,
        application_id=application_id,
        user_id=user_id,
    )
    content = await _build_content(
        db,
        application=application,
        job=job,
        resume=resume,
        user_id=user_id,
    )
    # The parent exists even on the very first generation. Serialize only publication,
    # keeping question generation outside the critical section.
    owner = await db.scalar(
        select(Application.id)
        .where(Application.id == application_id, Application.user_id == user_id)
        .with_for_update()
    )
    if owner is None:
        raise APIError(404, 40401, "投递记录不存在")
    pack = await _latest_pack(db, application_id=application_id, user_id=user_id)
    if pack is None:
        pack = SprintPack(
            user_id=user_id,
            application_id=application_id,
            content_json=content.model_dump(mode="json"),
        )
        db.add(pack)
    else:
        pack.content_json = content.model_dump(mode="json")
    await db.flush()
    await db.refresh(pack, attribute_names=["updated_at"])
    return pack


async def _latest_pack(db, *, application_id: UUID, user_id: UUID) -> SprintPack | None:
    return await db.scalar(
        select(SprintPack)
        .where(
            SprintPack.user_id == user_id,
            SprintPack.application_id == application_id,
        )
        .order_by(SprintPack.updated_at.desc(), SprintPack.id)
        .limit(1)
    )


async def get_sprint_pack(db, *, application_id: UUID, user_id: UUID) -> SprintPack:
    await _owned_application(db, application_id=application_id, user_id=user_id)
    pack = await _latest_pack(db, application_id=application_id, user_id=user_id)
    if pack is None:
        raise APIError(404, 40401, "该投递还没有生成突击包")
    return pack
