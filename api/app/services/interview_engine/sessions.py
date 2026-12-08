from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import BackgroundTasks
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
    MemorySource,
    Resume,
    User,
)
from app.schemas.interviews import InterviewSessionCreateBody
from app.schemas.resume import ResumeContent
from app.services.interview_engine.blueprint import (
    generate_questions,
    plan_blueprint,
)
from app.services.memory_engine.source import upsert_source
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_term, normalize_topic
from app.services.memory_recalculation import request_memory_recalculation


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


async def _candidate_pools(
    db,
    *,
    user_id: UUID,
    role_category: str,
    job: JobDescription | None,
    resume: Resume | None,
) -> dict[str, list[dict[str, Any]]]:
    pools: dict[str, list[dict[str, Any]]] = defaultdict(list)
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
    states = list(
        (
            await db.scalars(
                select(KnowledgeState).where(
                    KnowledgeState.user_id == user_id,
                    KnowledgeState.status.in_(("gap", "at_risk")),
                )
            )
        ).all()
    )
    for state in states:
        if state.topic_key not in TAXONOMY:
            continue
        issue = issue_by_topic.get(state.topic_key)
        pools["memory"].append(
            {
                "topic_key": state.topic_key,
                "topic_label": state.topic_label,
                "domain_group": state.domain_group,
                "quota_type": "memory",
                "previous_weakness": issue.title if issue else state.status,
                "difficulty_level": 1 if state.status == "gap" else 2,
                "priority": 5 if state.status == "gap" else 3,
            }
        )

    if job is not None:
        for requirement in job.parsed_requirements:
            if not isinstance(requirement, dict):
                continue
            topic = normalize_topic(
                str(requirement.get("skill_tag", "")) or str(requirement.get("text", ""))
            )
            if topic is None:
                topic = normalize_topic(str(requirement.get("text", "")))
            if topic is None:
                continue
            pools["jd"].append(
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

    role_topics = [
        topic
        for topic in TAXONOMY.values()
        if topic.role_category == role_category and topic.technical
    ]
    pools["foundation"].extend(
        {
            "topic_key": topic.topic_key,
            "topic_label": topic.topic_label,
            "domain_group": topic.domain_group,
            "quota_type": "foundation",
            "difficulty_level": 2,
        }
        for topic in role_topics
    )
    pools["behavior"].extend(
        {
            "topic_key": topic.topic_key,
            "topic_label": topic.topic_label,
            "domain_group": topic.domain_group,
            "quota_type": "behavior",
            "difficulty_level": 2,
        }
        for topic in TAXONOMY.values()
        if topic.role_category == "behavior"
    )

    for experience_id, excerpt in _resume_experiences(resume):
        normalized_excerpt = normalize_term(excerpt)
        for topic in TAXONOMY.values():
            if topic.role_category not in {role_category, "behavior"}:
                continue
            aliases = (*topic.aliases, topic.topic_label)
            if not any(normalize_term(alias) in normalized_excerpt for alias in aliases):
                continue
            pools["resume"].append(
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
    return pools


async def create_interview_session(
    db,
    *,
    user: User,
    body: InterviewSessionCreateBody,
) -> tuple[InterviewSession, list[InterviewTurn]]:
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
        if resume_id is None:
            resume_id = application.resume_id
    resume = None
    if resume_id is None:
        resume = await db.scalar(
            select(Resume)
            .where(Resume.user_id == user.id, Resume.is_primary.is_(True))
            .order_by(Resume.updated_at.desc())
            .limit(1)
        )
        resume_id = resume.id if resume else None
    elif resume is None:
        resume = await db.scalar(
            select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
        )
        if resume is None:
            raise APIError(404, 40401, "所選簡歷不存在")
    if job is None and resume is not None and resume.target_job_id is not None:
        job = await db.scalar(
            select(JobDescription).where(
                JobDescription.id == resume.target_job_id,
                JobDescription.user_id == user.id,
            )
        )

    days_until = body.days_until_interview
    if days_until is None and application is not None:
        next_interview = await db.scalar(
            select(InterviewSchedule.start_at)
            .where(
                InterviewSchedule.user_id == user.id,
                InterviewSchedule.application_id == application.id,
                InterviewSchedule.status == "upcoming",
                InterviewSchedule.start_at >= datetime.now(UTC),
            )
            .order_by(InterviewSchedule.start_at)
            .limit(1)
        )
        if next_interview is not None:
            days_until = max(0, (next_interview - datetime.now(UTC)).days)
    role_category = (
        job.role_category
        if job and job.role_category in {topic.role_category for topic in TAXONOMY.values()}
        else "backend"
    )
    pools = await _candidate_pools(
        db,
        user_id=user.id,
        role_category=role_category,
        job=job,
        resume=resume,
    )
    plan = plan_blueprint(
        candidates=pools,
        total_questions=body.total_questions,
        days_until=days_until,
        interview_type=body.interview_type,
        employment_type=user.target_level,
        role_category=role_category,
    )
    questions = await generate_questions(plan.slots)
    question_by_order = {question.order: question for question in questions}
    slots = [
        {
            **slot.model_dump(mode="json"),
            "question_text": question_by_order[slot.order].question_text,
        }
        for slot in plan.slots
    ]
    blueprint = {
        **plan.model_dump(mode="json", exclude={"slots"}),
        "role_category": role_category,
        "mode": body.mode,
        "slots": slots,
    }
    session = InterviewSession(
        user_id=user.id,
        session_kind="mock_interview",
        application_id=application.id if application else None,
        job_id=job.id if job else None,
        resume_id=resume_id,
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
    return {
        "session": {
            "id": str(session.id),
            "application_id": str(session.application_id) if session.application_id else None,
            "resume_id": str(session.resume_id) if session.resume_id else None,
            "interview_type": session.interview_type,
            "days_until_interview": session.days_until_interview,
            "status": session.status,
            "total_score": session.total_score,
            "verdict": session.verdict,
            "report": session.report_json,
            "blueprint": session.blueprint_json,
            "created_at": session.created_at,
            "completed_at": session.completed_at,
        },
        "turns": [serialize_turn(turn) for turn in turns],
        "current_turn_id": str(current_turn.id) if current_turn else None,
    }


async def get_owned_session(db, *, session_id: UUID, user_id: UUID, lock: bool = False):
    statement = select(InterviewSession).where(
        InterviewSession.id == session_id,
        InterviewSession.user_id == user_id,
    )
    if lock:
        statement = statement.with_for_update()
    session = await db.scalar(statement)
    if session is None:
        raise APIError(404, 40401, "模拟面试场次不存在")
    return session


async def load_session_turns(db, session_id: UUID) -> list[InterviewTurn]:
    return list(
        (
            await db.scalars(
                select(InterviewTurn)
                .where(InterviewTurn.session_id == session_id)
                .order_by(InterviewTurn.turn_index)
            )
        ).all()
    )


def _is_vague(answer: str) -> bool:
    compact = "".join(char for char in answer if char.isalnum() or "\u4e00" <= char <= "\u9fff")
    vague_terms = ("不知道", "忘了", "不太清楚", "挺好的", "做了优化")
    return len(compact) < 50 or any(term in compact for term in vague_terms)


def _followup_question(turn: InterviewTurn, index: int) -> str:
    topic = TAXONOMY.get(turn.topic_key)
    label = topic.topic_label if topic else turn.topic_key
    if index == 1:
        return f"你提到了{label}，能结合一次具体项目，讲讲关键实现步骤和你亲自负责的部分吗？"
    return f"再往边界条件深入一步：如果{label}相关链路发生故障或流量突增，你会如何定位并验证方案？"


def score_answer(answer: str) -> tuple[int, dict[str, Any]]:
    compact_length = len(
        "".join(char for char in answer if char.isalnum() or "\u4e00" <= char <= "\u9fff")
    )
    score = min(55, 28 + compact_length // 12)
    evidence_terms = ("例如", "比如", "线上", "指标", "因为", "所以", "方案", "结果", "QPS", "ms")
    evidence_count = sum(term.casefold() in answer.casefold() for term in evidence_terms)
    score = min(100, score + min(45, evidence_count * 9))
    improvements = []
    if compact_length < 100:
        improvements.append("补充一段真实场景和你承担的具体动作。")
    if evidence_count == 0:
        improvements.append("补充验证指标或结果，说明方案为什么有效。")
    if not improvements:
        improvements.append("继续压缩背景，把关键判断和结果放在回答前半段。")
    return score, {
        "score": score,
        "strengths": ["回答保留了与本题相关的个人经历线索。"] if evidence_count else [],
        "improvements": improvements,
        "evidence_quote": answer[:240],
        "skipped": False,
    }


def _memory_quote(answer: str) -> str | None:
    candidates = [
        part.strip() for part in re.split(r'["\\\r\n\t]+', answer) if len(part.strip()) >= 4
    ]
    return max(candidates, key=len)[:1200] if candidates else None


async def persist_mock_interview_memory(
    db,
    *,
    session: InterviewSession,
    turns: list[InterviewTurn],
    user_id: UUID,
    background_tasks: BackgroundTasks,
) -> UUID | None:
    answered_count = sum(
        bool(turn.answer_text) and not (turn.evaluation_json or {}).get("skipped")
        for turn in turns
    )
    observations: list[dict[str, Any]] = []
    retry_scores: list[dict[str, Any]] = []
    for turn in turns:
        if turn.answer_text and not (turn.evaluation_json or {}).get("skipped"):
            quote = _memory_quote(turn.answer_text)
            if quote is not None:
                has_retry = bool(turn.retry_answer_text and turn.retry_score is not None)
                weight = (0.5 if has_retry else 1.0) / max(1, answered_count)
                observations.append(
                    {
                        "topic_key": turn.topic_key,
                        "observation_type": "answer_eval",
                        "score_normalized": (turn.score or 0) / 100,
                        "difficulty_level": turn.difficulty_level,
                        "weight_fraction": weight,
                        "quote": quote,
                    }
                )
        if turn.retry_answer_text and turn.retry_score is not None:
            retry_quote = _memory_quote(turn.retry_answer_text)
            if retry_quote is not None:
                observations.append(
                    {
                        "topic_key": turn.topic_key,
                        "observation_type": "answer_eval",
                        "score_normalized": turn.retry_score / 100,
                        "difficulty_level": turn.difficulty_level,
                        "weight_fraction": 0.5 / max(1, answered_count),
                        "quote": retry_quote,
                    }
                )
            retry_scores.append(
                {
                    "turn_id": str(turn.id),
                    "initial_score": turn.score,
                    "retry_score": turn.retry_score,
                }
            )
    if not observations:
        return None
    prior_versions = list(
        (
            await db.scalars(
                select(MemorySource.version).where(
                    MemorySource.user_id == user_id,
                    MemorySource.source_type == "mock_interview",
                    MemorySource.ref_id == session.id,
                )
            )
        ).all()
    )
    version = max(prior_versions, default=0) + 1
    content_text = json.dumps(
        {
            "observations": observations,
            "session_id": str(session.id),
            "retry_scores": retry_scores,
        },
        ensure_ascii=False,
    )
    await upsert_source(
        db,
        user_id=user_id,
        source_type="mock_interview",
        ref_id=session.id,
        version=version,
        occurred_at=session.completed_at or datetime.now(UTC),
        content_text=content_text,
    )
    job = await request_memory_recalculation(db, user_id, background_tasks=background_tasks)
    return job.id


async def answer_turn(
    db,
    *,
    session_id: UUID,
    turn_id: UUID,
    user_id: UUID,
    answer_text: str,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user_id, lock=True)
    if session.status != "active":
        raise APIError(409, 40901, "本场模拟面试已结束")
    turn = await db.scalar(
        select(InterviewTurn)
        .where(InterviewTurn.id == turn_id, InterviewTurn.session_id == session.id)
        .with_for_update()
    )
    if turn is None:
        raise APIError(404, 40401, "面试题目不存在")
    turns = await load_session_turns(db, session.id)
    current = next((item for item in turns if item.evaluation_json is None), None)
    if current is None or current.id != turn.id:
        raise APIError(409, 40901, "请按顺序回答当前题目")

    followups = [dict(item) for item in (turn.followups_json or [])]
    turn.answer_text = f"{turn.answer_text}\n{answer_text}" if turn.answer_text else answer_text
    if followups and not followups[-1].get("answer"):
        followups[-1]["answer"] = answer_text
    if _is_vague(answer_text) and len(followups) < 2:
        next_index = len(followups) + 1
        question = _followup_question(turn, next_index)
        followups.append({"question": question, "answer": ""})
        turn.followups_json = followups
        await db.commit()
        return {
            "event": "followup",
            "turn_id": str(turn.id),
            "followup_index": next_index,
            "question_text": question,
            "current_turn_id": str(turn.id),
            "session_complete": False,
        }

    turn.followups_json = followups
    score, evaluation = score_answer(turn.answer_text)
    turn.score = score
    turn.evaluation_json = evaluation
    turns = await load_session_turns(db, session.id)
    next_turn = next((item for item in turns if item.evaluation_json is None), None)
    await db.commit()
    return {
        "event": "turn_complete",
        "turn_id": str(turn.id),
        "score": score,
        "evaluation": evaluation,
        "current_turn_id": str(next_turn.id) if next_turn else None,
        "next_question": next_turn.question_text if next_turn else None,
        "session_complete": next_turn is None,
    }


async def skip_turn(
    db,
    *,
    session_id: UUID,
    turn_id: UUID,
    user_id: UUID,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user_id, lock=True)
    if session.status != "active":
        raise APIError(409, 40901, "本场模拟面试已结束")
    turn = await db.scalar(
        select(InterviewTurn)
        .where(
            InterviewTurn.id == turn_id,
            InterviewTurn.session_id == session.id,
        )
        .with_for_update()
    )
    if turn is None:
        raise APIError(404, 40401, "面试题目不存在")
    current = await db.scalar(
        select(InterviewTurn)
        .where(
            InterviewTurn.session_id == session.id,
            InterviewTurn.evaluation_json.is_(None),
        )
        .order_by(InterviewTurn.turn_index)
        .limit(1)
    )
    if current is None or current.id != turn.id:
        raise APIError(409, 40901, "请按顺序跳过当前题目")
    turn.score = 0
    turn.evaluation_json = {"score": 0, "strengths": [], "improvements": [], "skipped": True}
    turns = await load_session_turns(db, session.id)
    next_turn = next((item for item in turns if item.evaluation_json is None), None)
    await db.commit()
    return {
        "event": "turn_complete",
        "turn_id": str(turn.id),
        "score": 0,
        "skipped": True,
        "current_turn_id": str(next_turn.id) if next_turn else None,
        "next_question": next_turn.question_text if next_turn else None,
        "session_complete": next_turn is None,
    }


async def finish_session(
    db,
    *,
    session_id: UUID,
    user_id: UUID,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user_id, lock=True)
    turns = await load_session_turns(db, session.id)
    if session.status == "completed" and session.report_json is not None:
        return {"report": session.report_json, "memory_job_id": None}
    for turn in turns:
        if turn.evaluation_json is None:
            turn.score = 0
            turn.evaluation_json = {
                "score": 0,
                "strengths": [],
                "improvements": ["本题未作答，可在下一次练习中继续。"],
                "skipped": True,
            }
    scores = [turn.score or 0 for turn in turns]
    total_score = round(sum(scores) / max(1, len(scores)))
    topic_radar = [
        {
            "topic_key": turn.topic_key,
            "topic_label": (
                TAXONOMY[turn.topic_key].topic_label
                if turn.topic_key in TAXONOMY
                else turn.topic_key
            ),
            "score": turn.score or 0,
        }
        for turn in turns
    ]
    weak_topics = [item for item in topic_radar if item["score"] < 75]
    ability_labels = ("知识准确", "表达结构", "项目 ownership", "问题拆解", "方案权衡", "岗位匹配")
    report = {
        "total_score": total_score,
        "verdict": (
            "strong" if total_score >= 80 else "steady" if total_score >= 65 else "needs_focus"
        ),
        "summary": "本次练习已完成。复盘低分考点并用真实项目补充证据。",
        "topic_radar": topic_radar,
        "general_abilities": [{"name": label, "score": total_score} for label in ability_labels],
        "weak_topics": weak_topics,
        "turn_count": len(turns),
        "answered_count": sum(bool(turn.answer_text) for turn in turns),
    }
    session.total_score = total_score
    session.verdict = report["verdict"]
    session.report_json = report
    session.status = "completed"
    session.completed_at = datetime.now(UTC)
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
