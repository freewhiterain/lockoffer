from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import (
    Application,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeState,
    MemoryIssue,
    Resume,
    ResumeRevision,
    SprintPack,
    User,
)
from app.schemas.sprint import SprintPackContent
from app.services.application_resumes import load_application_resume, lock_current_binding
from app.services.interview_engine.blueprint import (
    clamp_difficulty,
    generate_questions,
    plan_blueprint,
)
from app.services.interview_engine.directions import resolve_direction
from app.services.interview_engine.schedule import time_until_interview
from app.services.memory_engine.current import current_states
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic

_METRIC_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|倍|万|亿|千|ms|秒|QPS|TPS|并发|人|天|小时)",
    re.IGNORECASE,
)


def _job_revision():
    # Hash the inputs that shape the pack. Transaction timestamps can coincide,
    # and changes to city or salary alone should not require another model call.
    job = JobDescription
    data = func.jsonb_build_array(
        job.id,
        job.company,
        job.title,
        job.role_category,
        job.employment_type,
        job.parsed_requirements,
    )
    return func.encode(func.sha256(func.convert_to(cast(data, Text), "UTF8")), "hex")


async def _owned_application(db, *, application_id: UUID, user_id: UUID):
    application = await db.scalar(
        select(Application)
        .where(Application.id == application_id, Application.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if application is None:
        raise APIError(404, 40401, "投递记录不存在")
    row = (
        await db.execute(
            select(JobDescription, _job_revision())
            .where(JobDescription.id == application.job_id, JobDescription.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None:
        raise APIError(404, 40401, "岗位 JD 不存在")
    return application, row[0], row[1]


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


def _required_topics(job: JobDescription) -> dict[str, dict[str, Any]]:
    required = {}
    for item in job.parsed_requirements:
        if not isinstance(item, dict):
            continue
        topic = normalize_topic(str(item.get("skill_tag", ""))) or normalize_topic(
            str(item.get("text", ""))
        )
        if topic and (topic.topic_key not in required or item.get("must_have")):
            required[topic.topic_key] = item
    return required


async def _memory_gaps(
    db: AsyncSession, *, user_id: UUID, relevant: set[str], as_of: datetime
) -> tuple[list[KnowledgeState], dict[str, MemoryIssue]]:
    states = [
        state
        for state in await current_states(db, user_id=user_id, as_of=as_of)
        if state.topic_key in relevant and state.status in {"gap", "at_risk"}
    ]
    if not states:
        return [], {}
    issues = list(
        (
            await db.scalars(
                select(MemoryIssue).where(
                    MemoryIssue.user_id == user_id,
                    MemoryIssue.status.in_(("open", "recurred")),
                    MemoryIssue.topic_key.in_([state.topic_key for state in states]),
                )
            )
        ).all()
    )
    return states, {issue.topic_key: issue for issue in issues}


async def _recent_misses(
    db: AsyncSession, *, user_id: UUID, application_id: UUID, relevant: set[str]
) -> list[InterviewTurn]:
    return list(
        (
            await db.scalars(
                select(InterviewTurn)
                .join(InterviewSession, InterviewTurn.session_id == InterviewSession.id)
                .where(
                    InterviewSession.user_id == user_id,
                    InterviewSession.application_id == application_id,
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


class _SprintTopics:
    """Keep the strongest evidence for each topic, breaking ties by first source."""

    def __init__(self, employment_type: str) -> None:
        self._employment_type = employment_type
        self._ranked: dict[str, dict[str, Any]] = {}

    def _add(
        self,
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
        current = self._ranked.get(topic.topic_key)
        if current is None or priority > current["priority"]:
            self._ranked[topic.topic_key] = {
                "topic_key": topic.topic_key,
                "topic_label": topic.topic_label,
                "domain_group": topic.domain_group,
                "quota_type": source,
                "priority": priority,
                "jd_excerpt": excerpt if source == "jd" else "",
                "previous_weakness": weakness,
                "difficulty_level": clamp_difficulty(
                    self._employment_type, requested=3, quota_type=source
                ),
                "resume_excerpt": "",
            }

    def add_gaps(
        self, states: list[KnowledgeState], issue_by_topic: dict[str, MemoryIssue]
    ) -> None:
        for state in states:
            issue = issue_by_topic.get(state.topic_key)
            self._add(
                state.topic_key,
                priority=100 if state.status == "gap" else 80,
                source="memory",
                weakness=issue.title if issue else state.status,
            )

    def add_recent_misses(self, recent_turns: list[InterviewTurn]) -> None:
        for turn in recent_turns:
            self._add(
                turn.topic_key,
                priority=60 + (75 - (turn.score or 0)) / 10,
                source="memory",
                weakness=f"最近面试得分 {turn.score}，建议换场景复测。",
            )

    def add_requirements(self, required: dict[str, dict[str, Any]]) -> None:
        for key, requirement in required.items():
            self._add(
                key,
                priority=40 if requirement.get("must_have") else 20,
                source="jd",
                excerpt=str(requirement.get("text", ""))[:600],
            )

    def select(self, role_category: str) -> list[dict[str, Any]]:
        if len(self._ranked) < 5:
            baseline = plan_blueprint(
                candidates={},
                role_category=role_category,
                total_questions=5,
                focus_topic_keys=["beh.project_ownership"],
                days_until=2,
                employment_type=self._employment_type,
            )
            for slot in baseline.slots:
                self._add(
                    slot.topic_key, priority=2 if slot.is_focus else 1, source=slot.quota_type
                )

        return sorted(
            self._ranked.values(), key=lambda item: (-item["priority"], item["topic_key"])
        )[:5]


async def _top_questions(winners: list[dict[str, Any]]) -> list[dict[str, Any]]:
    slots = [{**candidate, "order": index} for index, candidate in enumerate(winners, start=1)]
    questions = await generate_questions(slots)
    question_by_topic = {question.topic_key: question for question in questions}
    return [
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


def _rescue_cards(
    states: list[KnowledgeState], issue_by_topic: dict[str, MemoryIssue]
) -> list[dict[str, Any]]:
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

    return rescue_cards


async def _build_content(
    db: AsyncSession,
    *,
    application: Application,
    job: JobDescription,
    resume: Resume | None,
    user_id: UUID,
) -> SprintPackContent:
    now = datetime.now(UTC)
    remaining = await time_until_interview(
        db, user_id=user_id, application_id=application.id, now=now
    )
    hours_until = int(remaining.total_seconds() // 3600) if remaining is not None else None
    direction = resolve_direction(
        job_category=job.role_category,
        job_title=job.title,
        target_role=await db.scalar(select(User.target_role).where(User.id == user_id)),
    )
    required = _required_topics(job)
    relevant = set(required) | {
        key
        for key, topic in TAXONOMY.items()
        if topic.role_category in {direction.category, "behavior"}
    }
    states, issue_by_topic = await _memory_gaps(db, user_id=user_id, relevant=relevant, as_of=now)
    topics = _SprintTopics(job.employment_type)
    topics.add_gaps(states, issue_by_topic)
    recent_turns = await _recent_misses(
        db, user_id=user_id, application_id=application.id, relevant=relevant
    )
    topics.add_recent_misses(recent_turns)
    topics.add_requirements(required)
    top_questions = await _top_questions(topics.select(direction.category))
    rescue_cards = _rescue_cards(states, issue_by_topic)
    resume_metrics = _extract_resume_metrics(resume)
    reverse_questions = [
        f"{job.company} 的 {job.title} 团队目前最希望新同学在入职前三个月推动哪类结果？",
        f"{job.title} 团队当前最关注的可靠性或交付指标是什么，团队如何复盘它？",
        "这个岗位通常会与哪些团队协作，遇到方案分歧时如何形成决策？",
    ]
    return SprintPackContent.model_validate(
        {
            "application_id": application.id,
            "resume_revision_id": application.resume_revision_id if resume else None,
            "resume_version": resume.version if resume else None,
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
    application, job, revision = await _owned_application(
        db,
        application_id=application_id,
        user_id=user_id,
    )
    resume = await load_application_resume(db, application=application, user_id=user_id)
    content = await _build_content(
        db,
        application=application,
        job=job,
        resume=resume,
        user_id=user_id,
    )
    # Lock parent before child, and only after the model request. A concurrent
    # edit must not replace a newer pack with the result of an earlier request.
    latest = await db.scalar(
        select(_job_revision())
        .where(JobDescription.id == job.id, JobDescription.user_id == user_id)
        .with_for_update(read=True)
    )
    if latest is None:
        raise APIError(404, 40401, "岗位 JD 不存在")
    if latest != revision:
        raise APIError(409, 40902, "生成期间岗位信息已变化，请刷新后重新生成")
    await lock_current_binding(db, application)
    snapshot = {**content.model_dump(mode="json"), "job_revision": revision}
    pack = await _latest_pack(
        db, application_id=application_id, user_id=user_id, current_only=False
    )
    if pack is None:
        pack = SprintPack(
            user_id=user_id,
            application_id=application_id,
            content_json=snapshot,
        )
        db.add(pack)
    else:
        pack.content_json = snapshot
    await db.flush()
    await db.refresh(pack, attribute_names=["updated_at"])
    return pack


def current_sprint_packs(user_id: UUID):
    # Explicit JSON nulls identify a pack generated without a snapshot. Legacy
    # packs have neither key and may have used a draft, so must be regenerated.
    return (
        select(SprintPack)
        .join(Application, Application.id == SprintPack.application_id)
        .join(JobDescription, JobDescription.id == Application.job_id)
        .outerjoin(Resume, and_(Resume.id == Application.resume_id, Resume.user_id == user_id))
        .outerjoin(
            ResumeRevision,
            and_(
                ResumeRevision.id == Application.resume_revision_id,
                ResumeRevision.resume_id == Resume.id,
            ),
        )
        .where(
            SprintPack.user_id == user_id,
            Application.user_id == user_id,
            JobDescription.user_id == user_id,
            SprintPack.content_json.contains(
                func.jsonb_build_object(
                    "job_revision",
                    _job_revision(),
                    "resume_revision_id",
                    ResumeRevision.id,
                    "resume_version",
                    ResumeRevision.version,
                )
            ),
            or_(ResumeRevision.id.is_not(None), SprintPack.content_json["resume_metrics"] == []),
        )
    )


async def _latest_pack(
    db, *, application_id: UUID, user_id: UUID, current_only: bool
) -> SprintPack | None:
    query = (
        current_sprint_packs(user_id)
        if current_only
        else select(SprintPack).where(SprintPack.user_id == user_id)
    )
    return await db.scalar(
        query.where(SprintPack.application_id == application_id)
        .order_by(SprintPack.updated_at.desc(), SprintPack.id)
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def get_sprint_pack(db, *, application_id: UUID, user_id: UUID) -> SprintPack:
    await _owned_application(db, application_id=application_id, user_id=user_id)
    pack = await _latest_pack(db, application_id=application_id, user_id=user_id, current_only=True)
    if pack is None:
        raise APIError(404, 40401, "该投递还没有生成突击包")
    return pack
