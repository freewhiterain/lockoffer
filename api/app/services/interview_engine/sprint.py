from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import (
    Application,
    JobDescription,
    KnowledgeState,
    MemoryIssue,
    Resume,
    ResumeRevision,
    SprintPack,
    User,
)
from app.providers.llm import resolve_user_llm
from app.schemas.sprint import SprintPackContent
from app.services.application_resumes import load_application_resume, lock_current_binding
from app.services.interview_engine.blueprint import (
    clamp_difficulty,
    generate_questions,
    plan_blueprint,
)
from app.services.interview_engine.directions import resolve_direction
from app.services.interview_engine.review_signals import REVIEW_THRESHOLD, TopicMiss, recent_misses
from app.services.interview_engine.sprint_evidence import extract_resume_metrics, topic_excerpts
from app.services.interview_engine.sprint_guidance import outline
from app.services.job_intake import requirement_topics
from app.services.memory_engine.current import current_states
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic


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


def _required_topics(job: JobDescription) -> dict[str, dict[str, Any]]:
    required = {}
    for item in job.parsed_requirements:
        if not isinstance(item, dict):
            continue
        for topic in requirement_topics(item):
            if topic.topic_key not in required or item.get("must_have"):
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

    def add_gaps(self, states: list[KnowledgeState]) -> None:
        for state in states:
            self._add(
                state.topic_key,
                priority=100 if state.status == "gap" else 80,
                source="memory",
                weakness=state.status,
            )

    def add_recent_misses(self, recent_turns: list[TopicMiss]) -> None:
        for turn in recent_turns:
            self._add(
                turn.topic_key,
                priority=60 + (REVIEW_THRESHOLD - turn.score) / 10,
                source="memory",
                weakness="recent_miss",
            )

    def add_requirements(self, required: dict[str, dict[str, Any]]) -> None:
        for key, requirement in required.items():
            self._add(
                key,
                priority=40 if requirement.get("must_have") else 20,
                source="jd",
                excerpt=str(requirement.get("text", ""))[:600],
            )

    def add_experiences(self, excerpts: dict[str, str], relevant: set[str]) -> None:
        for key in excerpts:
            if key in relevant:
                self._add(key, priority=10, source="resume")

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


def _basis(item: dict[str, Any]) -> str:
    if item["previous_weakness"] == "recent_miss":
        return "近期失分"
    if item["quota_type"] == "memory":
        return "优先复习"
    if item["quota_type"] == "jd":
        return "岗位必备" if item["priority"] == 40 else "岗位要求"
    if item["quota_type"] == "resume":
        return "简历经历"
    return "基础练习"


def _prompt_slot(item: dict[str, Any], order: int, excerpt: str | None) -> dict[str, Any]:
    slot = {**item, "order": order}
    # The generator forwards only the requested source. Keep the selection
    # reason separate from the single excerpt chosen for this prompt.
    if excerpt:
        slot.update(quota_type="resume", resume_excerpt=excerpt, jd_excerpt="")
    if item["previous_weakness"] == "recent_miss":
        slot["previous_weakness"] = "at_risk"
    return slot


async def _top_questions(
    winners: list[dict[str, Any]], excerpts: dict[str, str], user: User | None
) -> list[dict[str, Any]]:
    slots = [
        _prompt_slot(item, i, excerpts.get(item["topic_key"])) for i, item in enumerate(winners, 1)
    ]
    resolved = resolve_user_llm(user)
    if resolved.profile_id == "default":
        questions = await generate_questions(slots)
    else:
        questions = await generate_questions(
            slots, provider=resolved.provider, model=resolved.model_strong
        )
    prompts = {q.topic_key: q.question_text for q in questions}
    result = []
    for candidate in winners:
        key = candidate["topic_key"]
        evidence = excerpts.get(key)
        result.append(
            {
                "topic_key": key,
                "topic_label": candidate["topic_label"],
                "basis": _basis(candidate),
                "resume_evidence": evidence,
                "question_text": prompts[key],
                "answer_skeleton": outline(key, prompts[key], evidence),
            }
        )
    return result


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
    user = await db.get(User, user_id)
    direction = resolve_direction(
        job_category=job.role_category,
        job_title=job.title,
        target_role=user.target_role if user else None,
    )
    required = _required_topics(job)
    relevant = set(required) | {
        key
        for key, topic in TAXONOMY.items()
        if topic.role_category in {direction.category, "behavior"}
    }
    states, issue_by_topic = await _memory_gaps(db, user_id=user_id, relevant=relevant, as_of=now)
    topics = _SprintTopics(job.employment_type)
    topics.add_gaps(states)
    recent_turns = await recent_misses(
        db, user_id=user_id, application_id=application.id, relevant=relevant
    )
    topics.add_recent_misses(recent_turns)
    topics.add_requirements(required)
    excerpts = topic_excerpts(resume)
    topics.add_experiences(excerpts, relevant)
    top_questions = await _top_questions(topics.select(direction.category), excerpts, user)
    rescue_cards = _rescue_cards(states, issue_by_topic)
    resume_metrics = extract_resume_metrics(resume)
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
