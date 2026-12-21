from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.responses import APIError
from app.models import (
    Application,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    Resume,
    User,
)
from app.providers.llm import (
    LLMProvider,
    OpenAICompatibleProvider,
    ProfiledLLMProvider,
    create_llm_provider,
    resolve_user_llm,
)
from app.schemas.interviews import InterviewSessionCreateBody
from app.schemas.resume import ResumeContent
from app.services.application_resumes import load_application_resume, lock_current_binding
from app.services.interview_engine.blueprint import (
    InterviewBlueprint,
    generate_questions,
    plan_blueprint,
)
from app.services.interview_engine.dialogue import conversation_prompt
from app.services.interview_engine.directions import Direction, resolve_direction
from app.services.interview_engine.evaluation import (
    TurnEvalLLMResult,
    TurnGuidance,
    checked_followup,
    evaluate_answer_with_llm,
    supported_strengths,
)
from app.services.interview_engine.mock_evidence import persist_mock_interview_memory
from app.services.interview_engine.practice_report import build_practice_report
from app.services.interview_engine.prepared_audio import Preparation
from app.services.interview_engine.public_blueprint import public_blueprint
from app.services.interview_engine.question_bank import pick_bank_questions_for_slots
from app.services.interview_engine.schedule import time_until_interview
from app.services.interview_engine.scoring import score_answer
from app.services.interview_engine.story_clarity import verified_clarity
from app.services.interview_engine.turn_progress import (
    EvaluationLease,
    get_owned_session,
    load_session_turns,
    lock_step,
    require_idle,
)
from app.services.job_intake import requirement_topics
from app.services.memory_engine.review_queue import ranked_reviews
from app.services.memory_engine.taxonomy import TAXONOMY, topic_mentions


def _has_active_custom_profile(user: User | None) -> bool:
    preferences = user.preferences if user and isinstance(user.preferences, dict) else {}
    config = preferences.get("_llm_config", {})
    if not isinstance(config, dict):
        return False
    active_id = config.get("active_profile_id", "default")
    profiles = config.get("profiles", [])
    return (
        active_id != "default"
        and isinstance(profiles, list)
        and any(
            isinstance(profile, dict) and profile.get("id") == active_id for profile in profiles
        )
    )


def _text_excerpt(value: str, limit: int = 1000) -> str:
    return value.strip()[:limit]


def _resume_experiences(resume: Resume | None) -> list[tuple[str, str]]:
    if resume is None:
        return []
    try:
        content = ResumeContent.model_validate(resume.content_json)
    except ValueError:
        return []
    rows: list[tuple[str, str]] = []
    for section in ("internships", "projects"):
        for entry in getattr(content, section):
            label = getattr(entry, "company", "") or getattr(entry, "name", "") or section
            values = [label, getattr(entry, "role", "")]
            values.extend(getattr(entry, "tech_stack", []))
            values.extend(bullet.text for bullet in getattr(entry, "bullets", []))
            excerpt = _text_excerpt("\n".join(value for value in values if value))
            if excerpt:
                rows.append((entry.id, excerpt))
    return rows


def _job_candidates(job: JobDescription) -> list[dict[str, Any]]:
    candidates = []
    for requirement in job.parsed_requirements:
        if not isinstance(requirement, dict):
            continue
        for topic in requirement_topics(requirement):
            candidates.append(
                {
                    "topic_key": topic.topic_key,
                    "topic_label": topic.topic_label,
                    "domain_group": topic.domain_group,
                    "quota_type": "jd",
                    "jd_excerpt": str(requirement.get("text", ""))[:600],
                    "difficulty_level": 2,
                    "priority": 4 if requirement.get("must_have") else 2,
                }
            )

    return candidates


def _resume_candidates(resume: Resume | None, role_category: str) -> list[dict[str, Any]]:
    candidates = []
    for experience_id, excerpt in _resume_experiences(resume):
        for mention in topic_mentions(excerpt):
            topic = mention.topic
            if topic.role_category not in {role_category, "behavior"}:
                continue
            candidates.append(
                {
                    "topic_key": topic.topic_key,
                    "topic_label": topic.topic_label,
                    "domain_group": topic.domain_group,
                    "quota_type": "resume",
                    "experience_id": experience_id,
                    "resume_excerpt": excerpt,
                    "difficulty_level": 2,
                    "priority": 2,
                }
            )
    return candidates


async def _candidate_pools(
    db,
    *,
    user_id: UUID,
    role_category: str,
    job: JobDescription | None,
    resume: Resume | None,
) -> dict[str, list[dict[str, Any]]]:
    pools: dict[str, list[dict[str, Any]]] = defaultdict(list)
    # The memory engine has already applied the direct-evidence gate. A low
    # score on its own, a resume claim or an issue title cannot trigger review.
    reviews = await ranked_reviews(
        db, user_id=user_id, now=datetime.now(UTC), statuses={"gap", "at_risk"}
    )
    for item in reviews:
        pools["memory"].append(
            {
                "topic_key": item["topic_key"],
                "quota_type": "memory",
                "previous_weakness": item["status"],
                "priority": 5 if item["status"] == "gap" else 3,
            }
        )

    if job is not None and (requirements := _job_candidates(job)):
        pools["jd"] = requirements
    if experiences := _resume_candidates(resume, role_category):
        pools["resume"] = experiences
    return pools


@dataclass(frozen=True)
class _SessionContext:
    application: Application | None
    job: JobDescription | None
    resume: Resume | None
    days_until: int | None
    direction: Direction


async def _select_resume(db: AsyncSession, user_id: UUID, resume_id: UUID | None) -> Resume | None:
    if resume_id is None:
        return await db.scalar(
            select(Resume)
            .where(Resume.user_id == user_id, Resume.is_primary.is_(True))
            .order_by(Resume.updated_at.desc())
            .limit(1)
        )
    resume = await db.scalar(
        select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    )
    if resume is None:
        raise APIError(404, 40401, "所选简历不存在")
    return resume


async def _load_session_context(
    db: AsyncSession, user: User, body: InterviewSessionCreateBody
) -> _SessionContext:
    application = None
    job = None
    resume_id = body.resume_id
    if body.application_id is not None:
        application = await db.scalar(
            select(Application).where(
                Application.id == body.application_id,
                Application.user_id == user.id,
            )
        )
        if application is None:
            raise APIError(404, 40401, "投递记录不存在")
        job = await db.scalar(
            select(JobDescription).where(
                JobDescription.id == application.job_id,
                JobDescription.user_id == user.id,
            )
        )
    if application and application.resume_id and resume_id in (None, application.resume_id):
        # An unconfirmed historical selection must not silently use the latest draft.
        resume = await load_application_resume(db, application=application, user_id=user.id)
    else:
        resume = await _select_resume(db, user.id, resume_id)
    if job is None and resume is not None and resume.target_job_id is not None:
        job = await db.scalar(
            select(JobDescription).where(
                JobDescription.id == resume.target_job_id,
                JobDescription.user_id == user.id,
            )
        )

    days_until = body.days_until_interview
    if days_until is None and application is not None:
        remaining = await time_until_interview(
            db, user_id=user.id, application_id=application.id, now=datetime.now(UTC)
        )
        if remaining is not None:
            days_until = remaining.days
    direction = resolve_direction(
        job_category=job.role_category if job else None,
        job_title=job.title if job else None,
        target_role=user.target_role,
        role_category=body.role_category,
        focus_topic_keys=body.focus_topic_keys,
    )
    return _SessionContext(application, job, resume, days_until, direction)


@dataclass(frozen=True)
class _RecentQuestions:
    prompts: list[str]
    attempted: list[str]


async def _session_plan(
    db: AsyncSession, user: User, body: InterviewSessionCreateBody, context: _SessionContext
) -> tuple[InterviewBlueprint, _RecentQuestions]:
    role_category = context.direction.category
    job = context.job
    recent = (
        await db.execute(
            select(
                InterviewTurn.topic_key,
                InterviewTurn.question_text,
                (
                    InterviewTurn.answer_text.is_not(None)
                    | InterviewTurn.evaluation_json.is_not(None)
                ).label("attempted"),
            )
            .join(InterviewSession, InterviewTurn.session_id == InterviewSession.id)
            .where(
                InterviewSession.user_id == user.id,
                InterviewSession.session_kind.in_(("mock_interview", "mock")),
            )
            .order_by(
                InterviewSession.created_at.desc().nullslast(),
                InterviewSession.id,
                InterviewTurn.turn_index,
            )
            .limit(36)
        )
    ).all()
    pools = await _candidate_pools(
        db,
        user_id=user.id,
        role_category=role_category,
        job=job,
        resume=context.resume,
    )
    plan = plan_blueprint(
        candidates=pools,
        total_questions=body.total_questions,
        days_until=context.days_until,
        interview_type=body.interview_type,
        employment_type=(
            job.employment_type
            if job and job.employment_type in {"internship", "campus"}
            else user.target_level
        ),
        recent_topics=[item.topic_key for item in recent],
        focus_topic_keys=body.focus_topic_keys,
        role_category=role_category,
    )
    return plan, _RecentQuestions(
        prompts=[item.question_text for item in recent],
        attempted=[item.question_text for item in recent if item.attempted],
    )


async def _question_slots(
    db: AsyncSession, user: User, plan: InterviewBlueprint, recent_questions: _RecentQuestions
) -> tuple[list[dict[str, Any]], int]:
    bank_by_order = await pick_bank_questions_for_slots(
        db,
        plan.slots,
        recent_questions=recent_questions.prompts,
        attempted_questions=recent_questions.attempted,
    )
    unmatched_slots = [slot for slot in plan.slots if slot.order not in bank_by_order]
    has_custom_profile = _has_active_custom_profile(user)
    resolved_llm = resolve_user_llm(user) if has_custom_profile else None
    generated = (
        await generate_questions(
            unmatched_slots,
            recent_questions=recent_questions.prompts,
            provider=(
                ProfiledLLMProvider(resolved_llm, get_settings())
                if resolved_llm is not None
                else None
            ),
        )
        if unmatched_slots
        else []
    )
    question_by_order = {question.order: question.question_text for question in generated}
    slots = []
    for slot in plan.slots:
        bank_item = bank_by_order.get(slot.order)
        if bank_item is not None:
            slots.append(
                {
                    **slot.model_dump(mode="json"),
                    "question_text": bank_item.question_text,
                    "bank_question_id": str(bank_item.id),
                    "rubric": bank_item.rubric_json,
                    "followup_hints": bank_item.followups_json,
                    "reference_outline": bank_item.reference_outline,
                    "common_pitfalls": bank_item.common_pitfalls,
                }
            )
        else:
            slots.append(
                {
                    **slot.model_dump(mode="json"),
                    "question_text": question_by_order[slot.order],
                }
            )
    return slots, len(bank_by_order)


def _serialize_blueprint(
    plan: InterviewBlueprint,
    direction: Direction,
    mode: str,
    slots: list[dict[str, Any]],
    bank_count: int,
) -> dict[str, Any]:
    return {
        **plan.model_dump(mode="json", exclude={"slots"}),
        "role_category": direction.category,
        "role_source": direction.source,
        "role_note": direction.note,
        "coverage": {
            "by_quota": {
                bucket: sum(slot.quota_type == bucket for slot in plan.slots)
                for bucket in plan.quotas
            },
            "distinct_topics": len({slot.topic_key for slot in plan.slots}),
            "bank_questions": bank_count,
            "focus_topic_keys": [slot.topic_key for slot in plan.slots if slot.is_focus],
            "focus_share": round(sum(s.is_focus for s in plan.slots) / len(plan.slots), 3),
        },
        "mode": mode,
        "slots": slots,
    }


async def create_interview_session(
    db,
    *,
    user: User,
    body: InterviewSessionCreateBody,
) -> tuple[InterviewSession, list[InterviewTurn]]:
    context = await _load_session_context(db, user, body)
    plan, recent_questions = await _session_plan(db, user, body, context)
    slots, bank_count = await _question_slots(db, user, plan, recent_questions)
    blueprint = _serialize_blueprint(plan, context.direction, body.mode, slots, bank_count)
    if application := context.application:
        await lock_current_binding(db, application)
        if context.resume and context.resume.id == application.resume_id:
            blueprint["resume_revision_id"] = str(application.resume_revision_id)
            blueprint["resume_version"] = context.resume.version
    session = InterviewSession(
        user_id=user.id,
        session_kind="mock_interview",
        application_id=context.application.id if context.application else None,
        job_id=context.job.id if context.job else None,
        resume_id=context.resume.id if context.resume else None,
        interview_type=body.interview_type,
        days_until_interview=plan.strategy.days_until,
        blueprint_json=blueprint,
        status="active",
    )
    db.add(session)
    await db.flush()
    turns = [
        InterviewTurn(
            session_id=session.id,
            turn_index=slot["order"],
            quota_type=slot["quota_type"],
            topic_key=slot["topic_key"],
            difficulty_level=slot["difficulty_level"],
            question_text=slot["question_text"],
            followups_json=[],
        )
        for slot in slots
    ]
    db.add_all(turns)
    await db.flush()
    return session, turns


def serialize_turn(turn: InterviewTurn) -> dict[str, Any]:
    followups = turn.followups_json if isinstance(turn.followups_json, list) else []
    return {
        "id": str(turn.id),
        "turn_index": turn.turn_index,
        "quota_type": turn.quota_type,
        "topic_key": turn.topic_key,
        "difficulty_level": turn.difficulty_level,
        "question_text": turn.question_text,
        "followups": followups,
        "answer_text": turn.answer_text,
        "score": turn.score,
        "evaluation": turn.evaluation_json,
        "retry_question_text": turn.retry_question_text,
        "retry_answer_text": turn.retry_answer_text,
        "retry_score": turn.retry_score,
        "retry_diff_summary": turn.retry_diff_summary,
        "status": "completed" if turn.evaluation_json is not None else "active",
    }


def serialize_session(
    session: InterviewSession,
    turns: list[InterviewTurn],
) -> dict[str, Any]:
    current_turn = next((turn for turn in turns if turn.evaluation_json is None), None)
    items = []
    for turn in turns:
        item = serialize_turn(turn)
        if session.is_mock and session.status == "active" and turn is current_turn:
            item["question_text"] = conversation_prompt(turn, turns)
        items.append(item)
    return {
        "session": {
            "id": str(session.id),
            "session_kind": session.source_kind,
            "application_id": str(session.application_id) if session.application_id else None,
            "resume_id": str(session.resume_id) if session.resume_id else None,
            "interview_type": session.interview_type,
            "days_until_interview": session.days_until_interview,
            "status": session.status,
            "total_score": session.total_score,
            "verdict": session.verdict,
            "report": session.report_json,
            "blueprint": public_blueprint(session.blueprint_json)
            if session.is_mock and session.status == "active"
            else session.blueprint_json,
            "created_at": session.created_at,
            "completed_at": session.completed_at,
        },
        "turns": items,
        "current_turn_id": str(current_turn.id) if current_turn else None,
    }


def _is_vague(answer: str) -> bool:
    compact = "".join(char for char in answer if char.isalnum() or "\u4e00" <= char <= "\u9fff")
    vague_terms = ("不知道", "忘了", "不太清楚", "挺好的", "做了优化")
    return len(compact) < 50 or any(term in compact for term in vague_terms)


def _slot_metadata(session: InterviewSession, turn_index: int) -> dict[str, Any]:
    blueprint = session.blueprint_json if isinstance(session.blueprint_json, dict) else {}
    slots = blueprint.get("slots") if isinstance(blueprint.get("slots"), list) else []
    for slot in slots:
        if isinstance(slot, dict) and slot.get("order") == turn_index:
            return slot
    return {}


def _followup_question(
    turn: InterviewTurn,
    index: int,
    *,
    followup_hints: list[str] | None = None,
) -> str:
    if followup_hints and 1 <= index <= len(followup_hints):
        hint = str(followup_hints[index - 1]).strip()
        if len(hint) >= 8:
            return hint
    topic = TAXONOMY.get(turn.topic_key)
    label = topic.topic_label if topic else turn.topic_key
    if index == 1:
        return f"你提到了{label}，能结合一次具体项目，讲讲关键实现步骤和你亲自负责的部分吗？"
    return f"再往边界条件深入一步：如果{label}相关链路发生故障或流量突增，你会如何定位并验证方案？"


def _next_followup(
    turn: InterviewTurn,
    answer_text: str,
    followup_count: int,
    llm_result: TurnEvalLLMResult | None,
    guidance: TurnGuidance,
) -> str | None:
    asked = [turn.question_text, *(item["question"] for item in turn.followups_json or [])]
    if llm_result is not None:
        return llm_result.next_question(asked, answer_text)
    if _is_vague(answer_text):
        proposed = _followup_question(
            turn, followup_count + 1, followup_hints=guidance.followup_hints
        )
        return checked_followup(proposed, asked, answer_text)
    return None


def _turn_evidence(result: TurnEvalLLMResult, replies: list[str]) -> tuple[list[str], str | None]:
    """Keep each claim with its own quote, never spanning two separate answers."""
    verified = []
    for item in result.evidence:
        for age, reply in enumerate(reversed(replies)):
            if claims := supported_strengths(reply, result.score, [item.comment], [item.quote]):
                verified.append((age, claims[0], item.quote.strip()))
                break
    # A short correction can supersede a lengthy initial answer. For lower grades
    # keep the original context instead of presenting a strength as the reason.
    if result.score >= 75:
        verified.sort(key=lambda entry: entry[0])
    quote = verified[0][2] if verified and result.score >= 75 else None
    return [claim for _, claim, _ in verified[:2]], quote


def _turn_score(
    answer_text: str,
    llm_result: TurnEvalLLMResult | None,
    guidance: TurnGuidance,
    *,
    replies: list[str] | None = None,
) -> tuple[int, dict[str, Any]]:
    if llm_result is None:
        return score_answer(
            answer_text,
            rubric=guidance.rubric,
            reference_outline=guidance.reference_outline,
        )
    strengths, quote = _turn_evidence(llm_result, replies or [answer_text])
    evaluation: dict[str, Any] = {
        "score": llm_result.score,
        "strengths": strengths,
        "improvements": [item.strip() for item in llm_result.improvements if item.strip()][:2],
        "evidence_quote": quote or answer_text[:240],
        "skipped": False,
    }
    if guidance.reference_outline:
        evaluation["reference_answer"] = guidance.reference_outline
    elif llm_result.score < 75 and llm_result.review_hint:
        hint = llm_result.review_hint.strip()
        if 4 <= len(hint) <= 240:
            evaluation["reference_answer"] = f"AI 参考思路 · {hint}"
    if llm_result.score < 75 and not evaluation["improvements"]:
        evaluation["improvements"] = [
            "对照下方参考思路，逐项指出自己的回答漏了什么，再用自己的话回答一次。"
            if evaluation.get("reference_answer")
            else "先用一句话直接回答原题，再补充一个能验证该结论的例子。"
        ]
    return llm_result.score, evaluation


@dataclass(frozen=True)
class _Answer:
    original: str
    followups: list[dict[str, Any]]
    combined: str
    duration: int | None

    @classmethod
    def prepare(
        cls, turn: InterviewTurn, text: str, seconds: int | None, *, legacy: bool
    ) -> _Answer:
        # The stored answer includes all prior replies. Strip only their exact suffix,
        # preserving paragraph breaks and deliberate repetitions in the initial answer.
        followups = [dict(item) for item in (turn.followups_json or [])]
        previous = [item["answer"] for item in followups if item.get("answer")]
        prior = turn.answer_text or ""
        original = prior.removesuffix("".join(f"\n{a}" for a in previous))
        if legacy and followups and (text == original or text in previous):
            raise APIError(409, 40901, "该回答已提交，请查看最新追问")
        if followups:
            followups[-1]["answer"] = text
        # Mixing typed and spoken answers makes the overall speed unreliable.
        duration = None
        if seconds and (not prior or turn.audio_duration_sec):
            duration = (turn.audio_duration_sec or 0) + seconds
        return cls(original or text, followups, f"{prior}\n{text}" if prior else text, duration)


def _evaluation_provider(user: User) -> LLMProvider | None:
    settings = get_settings()
    if _has_active_custom_profile(user):
        return ProfiledLLMProvider(resolve_user_llm(user), settings)
    if settings.llm_provider == "mock":
        return None
    return create_llm_provider()


async def _model_evaluation(
    provider: LLMProvider, question: str, answer: _Answer, guidance: TurnGuidance
) -> TurnEvalLLMResult | None:
    try:
        return await evaluate_answer_with_llm(
            question_text=question,
            answer_text=answer.original,
            followups=answer.followups,
            rubric=guidance.rubric,
            followup_hints=guidance.followup_hints,
            reference_outline=guidance.reference_outline,
            llm_provider=provider,
        )
    except (TimeoutError, httpx.HTTPError):
        # An outage says nothing about the candidate. Keep their current step
        # available and let them decide whether to make another paid request.
        raise APIError(503, 50303, "评分服务暂时不可用，本题未提交。请稍后重试。") from None
    except ValueError:
        # Malformed structured responses retain the existing local estimate.
        return None


async def _apply_answer(
    db: AsyncSession,
    turn: InterviewTurn,
    answer: _Answer,
    guidance: TurnGuidance,
    llm_result: TurnEvalLLMResult | None,
    *,
    model_requested: bool,
    is_demo: bool = False,
) -> dict[str, Any]:
    latest = answer.followups[-1]["answer"] if answer.followups else answer.original
    question = _next_followup(turn, latest, len(answer.followups), llm_result, guidance)
    turn.answer_text = answer.combined
    turn.audio_duration_sec = answer.duration
    if question:
        turn.followups_json = [*answer.followups, {"question": question, "answer": ""}]
        return {
            "event": "followup",
            "turn_id": str(turn.id),
            "followup_index": len(turn.followups_json),
            "question_text": question,
            "current_turn_id": str(turn.id),
            "session_complete": False,
        }
    turn.followups_json = answer.followups
    replies = [answer.original, *(item["answer"] for item in answer.followups)]
    score, evaluation = _turn_score(
        answer.combined,
        llm_result,
        guidance,
        replies=replies,
    )
    evaluation["used_fallback"] = llm_result is None
    if model_requested and (llm_result is None or llm_result.needs_followup):
        # A rejected follow-up carries an interim score, not a final judgement.
        # Preserve its provenance separately from local fallback scoring.
        evaluation["provisional"] = True
    elif llm_result and not llm_result.needs_followup and not is_demo:
        grades = verified_clarity(
            llm_result.followup_clarity,
            replies=replies,
            questions=[item["question"] for item in answer.followups],
        )
        if grades:
            evaluation["followup_clarity"] = [item.model_dump() for item in grades]
    return await _complete_turn(db, turn, score, evaluation)


async def answer_turn(
    db: AsyncSession,
    *,
    session_id: UUID,
    turn_id: UUID,
    user_id: UUID,
    answer_text: str,
    audio_seconds: int | None = None,
    demo_transcript: bool = False,
    expected_followup_index: int | None = None,
    prepare_reader: Callable[[], Preparation | None] | None = None,
    interaction_mode: Literal["text", "voice"] | None = None,
    live_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    session, turn = await lock_step(
        db,
        session_id=session_id,
        turn_id=turn_id,
        user_id=user_id,
        expected=expected_followup_index,
    )
    await require_idle(db, turn)
    answer = _Answer.prepare(
        turn, answer_text, audio_seconds, legacy=expected_followup_index is None
    )
    guidance = TurnGuidance.from_slot(_slot_metadata(session, turn.turn_index))
    provider = _evaluation_provider(await db.get(User, user_id))
    mode = interaction_mode or (session.blueprint_json or {}).get("mode")
    if mode == "voice" and isinstance(provider, OpenAICompatibleProvider):
        provider = provider.for_live_turn(live_client)
    prompt = turn.question_text
    lease = await EvaluationLease.reserve(db, turn, user_id) if provider is not None else None
    pending = None
    try:
        llm_result = None
        if lease is not None and provider is not None:
            if prepare_reader and mode == "voice":
                pending = prepare_reader()
            llm_result = await _model_evaluation(provider, prompt, answer, guidance)
            session, turn = await lease.reclaim(db)
        if demo_transcript:
            session.blueprint_json = {**(session.blueprint_json or {}), "demo_transcript": True}
        result = await _apply_answer(
            db,
            turn,
            answer,
            guidance,
            llm_result,
            model_requested=provider is not None,
            is_demo=bool((session.blueprint_json or {}).get("demo_transcript")),
        )
        await db.commit()
        if pending and result["current_turn_id"]:
            pending.target = (
                session_id,
                UUID(result["current_turn_id"]),
                result.get("followup_index", 0),
            )
        return result
    except (asyncio.CancelledError, Exception):
        if lease is not None:
            await lease.release(db)
        raise
    finally:
        if pending and pending.target is None:
            pending.cancel()


async def _complete_turn(
    db: AsyncSession, turn: InterviewTurn, score: int, evaluation: dict[str, Any]
) -> dict[str, Any]:
    turn.score = score
    turn.evaluation_json = evaluation
    # Autoflush publishes this turn to the following query within the same transaction.
    turns = await load_session_turns(db, turn.session_id)
    next_turn = next((row for row in turns if row.evaluation_json is None), None)
    return {
        "event": "turn_complete",
        "turn_id": str(turn.id),
        "score": score,
        **({"skipped": True} if evaluation.get("skipped") else {"evaluation": evaluation}),
        "current_turn_id": str(next_turn.id) if next_turn else None,
        "next_question": conversation_prompt(next_turn, turns) if next_turn else None,
        "session_complete": next_turn is None,
    }


async def skip_turn(
    db: AsyncSession,
    *,
    session_id: UUID,
    turn_id: UUID,
    user_id: UUID,
    expected_followup_index: int | None = None,
) -> dict[str, Any]:
    _, turn = await lock_step(
        db,
        session_id=session_id,
        turn_id=turn_id,
        user_id=user_id,
        expected=expected_followup_index,
    )
    await require_idle(db, turn)
    result = await _complete_turn(
        db, turn, 0, {"score": 0, "strengths": [], "improvements": [], "skipped": True}
    )
    await db.commit()
    return result


async def finish_session(
    db,
    *,
    session_id: UUID,
    user_id: UUID,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user_id, lock=True)
    if not session.is_mock:
        raise APIError(409, 40901, "录音复盘由转写任务完成")
    if session.status == "completed" and session.report_json is not None:
        return {"report": session.report_json, "memory_job_id": None}
    if session.status != "active":
        raise APIError(409, 40901, "当前场次无法结算")
    turns = await load_session_turns(db, session.id)
    for turn in turns:
        if turn.evaluation_json is None:
            await require_idle(db, turn)
            turn.score = 0
            turn.evaluation_json = {
                "score": 0,
                "strengths": [],
                "improvements": ["本题未作答，可在下一次练习中继续。"],
                "skipped": True,
            }
    scores = [turn.score or 0 for turn in turns]
    total_score = round(sum(scores) / max(1, len(scores)))
    session.total_score = total_score
    session.status = "completed"
    session.completed_at = datetime.now(UTC)
    result = await build_practice_report(db, session, turns)
    session.verdict = result.verdict
    report = result.model_dump(mode="json")
    session.report_json = report
    await db.flush()

    memory_job = await persist_mock_interview_memory(
        db,
        session=session,
        turns=turns,
        user_id=user_id,
        background_tasks=background_tasks,
    )
    await db.commit()
    return {"report": report, "memory_job_id": str(memory_job) if memory_job else None}
