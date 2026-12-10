from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.v1.auth import CurrentUser, Database, _auth_metadata
from app.core.responses import APIError, success_response
from app.core.security import InvalidTokenError, decode_token
from app.models import (
    InterviewSession,
    InterviewTurn,
    KnowledgeState,
    MemoryIssue,
    MemorySource,
    User,
)
from app.providers.llm import resolve_user_llm
from app.providers.speech import SpeechProvider, create_speech_provider
from app.schemas.interviews import InterviewAnswerBody, InterviewSessionCreateBody
from app.schemas.reviews import AudioReviewReport, PostInterviewChecklistBody
from app.services.interview_engine.question_bank import search_question_bank
from app.services.interview_engine.retry import start_retry_question, submit_retry_answer
from app.services.interview_engine.sessions import (
    answer_turn,
    create_interview_session,
    finish_session,
    get_owned_session,
    load_session_turns,
    serialize_session,
    skip_turn,
)
from app.services.memory_engine.source import upsert_source
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic
from app.services.memory_recalculation import request_memory_recalculation

router = APIRouter()
_REPORT_WORD_RE = re.compile(r"[A-Za-z0-9]+|[\u3400-\u9fff]")
_REPORT_DIMENSIONS = ("表达清晰", "结构化思考", "分析判断", "专业深度", "协作影响", "反思学习")


def _legacy_report_data(
    session: InterviewSession,
    turns: list[InterviewTurn],
) -> AudioReviewReport:
    old = session.report_json if isinstance(session.report_json, dict) else {}
    score = old.get("overall_score", old.get("total_score", session.total_score or 0))
    score = max(0, min(100, int(score)))
    verdict = old.get("verdict", session.verdict)
    if verdict == "steady":
        verdict = "borderline"
    if verdict not in {"strong", "borderline", "needs_focus"}:
        verdict = "strong" if score >= 80 else "borderline" if score >= 65 else "needs_focus"

    report_turns = []
    radar = []
    candidate_texts = []
    followup_count = 0
    duration_seconds = 0
    for index, turn in enumerate(turns, start=1):
        evaluation = turn.evaluation_json if isinstance(turn.evaluation_json, dict) else {}
        topic = TAXONOMY.get(turn.topic_key)
        topic_label = topic.topic_label if topic else turn.topic_key
        followups = [
            str(item.get("question", "")).strip()
            for item in (turn.followups_json or [])
            if isinstance(item, dict) and item.get("question")
        ]
        followup_count += len(followups)
        duration_seconds += turn.audio_duration_sec or 0
        answer_text = turn.answer_text or "本题未作答。"
        candidate_texts.append(turn.answer_text or "")
        quote = evaluation.get("quote")
        quote_verified = bool(
            isinstance(quote, str)
            and evaluation.get("quote_verified") is True
            and quote in answer_text
        )
        report_turns.append(
            {
                "turn_index": index,
                "topic_key": turn.topic_key,
                "topic_label": topic_label,
                "score": max(0, min(100, turn.score or 0)),
                "question_text": turn.question_text,
                "followups": followups,
                "answer_text": answer_text,
                "quote": quote if quote_verified else None,
                "quote_verified": quote_verified,
                "strengths": evaluation.get("strengths", []),
                "blindspots": evaluation.get("blindspots", evaluation.get("improvements", [])),
                "reference_answer": evaluation.get(
                    "reference_answer", "建议结合项目背景、个人动作、结果和复盘补充回答。"
                ),
                "used_fallback": bool(evaluation.get("used_fallback", False)),
            }
        )
        radar.append(
            {
                "turn_index": index,
                "topic_key": turn.topic_key,
                "topic_label": topic_label,
                "score": max(0, min(100, turn.score or 0)),
                "target_score": 65,
                "passed": (turn.score or 0) >= 65,
            }
        )

    abilities = old.get("general_abilities")
    current = [score] * len(_REPORT_DIMENSIONS)
    if isinstance(abilities, list):
        for index, item in enumerate(abilities[: len(current)]):
            if isinstance(item, dict) and isinstance(item.get("score"), int):
                current[index] = max(0, min(100, item["score"]))
    elif isinstance(abilities, dict) and isinstance(abilities.get("current"), list):
        if len(abilities["current"]) == len(current):
            current = [max(0, min(100, int(value))) for value in abilities["current"]]

    words = len(_REPORT_WORD_RE.findall("\n".join(candidate_texts)))
    words_per_min = (
        max(1, round(words / duration_seconds * 60))
        if duration_seconds >= 15
        else (min(220, max(120, round(words * 1.4))) if words > 0 else 0)
    )
    date_value = session.completed_at or session.created_at or datetime.now(UTC)
    previous_score = old.get("previous_score")
    if not isinstance(previous_score, int) or not 0 <= previous_score <= 100:
        previous_score = None
    return AudioReviewReport(
        overall_score=score,
        previous_score=previous_score,
        verdict=verdict,
        verdict_label=str(old.get("verdict_label") or old.get("summary") or "本场面试复盘已完成。"),
        speech_stats={
            "duration_min": round(duration_seconds / 60, 1),
            "words_per_min": words_per_min,
            "followup_count": followup_count,
        },
        topic_radar=radar,
        general_abilities={
            "dimensions": list(_REPORT_DIMENSIONS),
            "current": current,
            "historical_avg": current,
        },
        mastery_trend=[{"date": date_value.strftime("%m-%d"), "score": score}],
        memory_updates=[],
        turns=report_turns,
    )


def _session_report_data(
    session: InterviewSession,
    turns: list[InterviewTurn],
) -> AudioReviewReport:
    report = session.report_json if isinstance(session.report_json, dict) else {}
    if "overall_score" in report and "speech_stats" in report:
        return AudioReviewReport.model_validate(report)
    return _legacy_report_data(session, turns)


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def get_interview_speech_provider() -> SpeechProvider:
    return create_speech_provider()


@router.get("")
async def interview_home(
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    sessions = list(
        (
            await db.scalars(
                select(InterviewSession)
                .where(InterviewSession.user_id == user.id)
                .order_by(InterviewSession.created_at.desc())
                .limit(20)
            )
        ).all()
    )
    states = list(
        (await db.scalars(select(KnowledgeState).where(KnowledgeState.user_id == user.id))).all()
    )
    issues = list(
        (
            await db.scalars(
                select(MemoryIssue)
                .where(
                    MemoryIssue.user_id == user.id,
                    MemoryIssue.status.in_(("open", "recurred")),
                )
                .order_by(MemoryIssue.severity.desc(), MemoryIssue.updated_at.desc())
                .limit(8)
            )
        ).all()
    )
    latest = sessions[0] if sessions else None
    recent_failure = next(
        (item for item in sessions if item.report_json and item.report_json.get("weak_topics")),
        None,
    )
    def _format_recommended_topic() -> dict[str, str] | None:
        if recent_failure:
            raw_topic = recent_failure.report_json["weak_topics"][0]
            if isinstance(raw_topic, dict):
                key = str(raw_topic.get("topic_key", ""))
                topic_meta = TAXONOMY.get(key)
                return {
                    "topic_key": key,
                    "label": str(
                        raw_topic.get("label")
                        or (topic_meta.topic_label if topic_meta else key)
                    ),
                }
            key = str(raw_topic)
            topic_meta = TAXONOMY.get(key)
            return {
                "topic_key": key,
                "label": topic_meta.topic_label if topic_meta else key,
            }
        if issues:
            topic_meta = TAXONOMY.get(issues[0].topic_key)
            return {
                "topic_key": issues[0].topic_key,
                "label": topic_meta.topic_label if topic_meta else issues[0].title,
            }
        return None

    return _success(
        request,
        {
            "memory_summary": {
                "assessed_topics": sum(state.status != "unassessed" for state in states),
                "at_risk_topics": sum(state.status == "at_risk" for state in states),
                "gap_topics": sum(state.status == "gap" for state in states),
                "mastered_topics": sum(state.status == "mastered" for state in states),
            },
            "issues": [
                {
                    "topic_key": issue.topic_key,
                    "title": issue.title,
                    "severity": issue.severity,
                    "status": issue.status,
                }
                for issue in issues
            ],
            "continue_session": (
                {"id": str(latest.id), "status": latest.status}
                if latest and latest.status == "active"
                else None
            ),
            "recommended_topic": _format_recommended_topic(),
            "sessions": [
                {
                    "id": str(session.id),
                    "status": session.status,
                    "interview_type": session.interview_type,
                    "total_score": session.total_score,
                    "verdict": session.verdict,
                    "created_at": session.created_at,
                }
                for session in sessions
            ],
        },
    )


@router.get("/sessions")
async def list_interview_sessions(
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    sessions = list(
        (
            await db.scalars(
                select(InterviewSession)
                .where(InterviewSession.user_id == user.id)
                .order_by(InterviewSession.created_at.desc())
            )
        ).all()
    )
    return _success(
        request,
        {
            "items": [
                {
                    "id": str(session.id),
                    "status": session.status,
                    "interview_type": session.interview_type,
                    "total_score": session.total_score,
                    "verdict": session.verdict,
                    "created_at": session.created_at,
                }
                for session in sessions
            ],
            "total": len(sessions),
        },
    )


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def start_interview_session(
    body: InterviewSessionCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    session, turns = await create_interview_session(db, user=user, body=body)
    await db.commit()
    return _success(request, serialize_session(session, turns))


@router.get("/sessions/{session_id}")
async def get_interview_session(
    session_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user.id)
    turns = await load_session_turns(db, session.id)
    return _success(request, serialize_session(session, turns))


@router.get("/sessions/{session_id}/report")
async def get_interview_session_report(
    session_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user.id)
    if session.status != "completed" or session.report_json is None:
        raise APIError(409, 40901, "面试报告尚未生成")
    turns = await load_session_turns(db, session.id)
    report = _session_report_data(session, turns)
    return _success(
        request,
        {
            "session": {
                "id": str(session.id),
                "session_kind": session.session_kind,
                "interview_type": session.interview_type,
                "status": session.status,
                "application_id": str(session.application_id) if session.application_id else None,
                "job_id": str(session.job_id) if session.job_id else None,
                "resume_id": str(session.resume_id) if session.resume_id else None,
                "total_score": session.total_score,
                "verdict": session.verdict,
                "created_at": session.created_at,
                "completed_at": session.completed_at,
            },
            "source_reliability": 1.0 if session.session_kind == "real_audio_review" else 0.8,
            "report": report.model_dump(mode="json"),
            "post_checklist": session.post_checklist,
        },
    )


@router.post("/sessions/{session_id}/post-checklist")
async def save_post_interview_checklist(
    session_id: UUID,
    body: PostInterviewChecklistBody,
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    session = await get_owned_session(db, session_id=session_id, user_id=user.id, lock=True)
    if session.session_kind != "real_audio_review" or session.status != "completed":
        raise APIError(404, 40401, "真实面试复盘不存在")

    normalized = []
    for raw_topic in body.asked_topics:
        topic = normalize_topic(raw_topic)
        if topic is None:
            raise APIError(422, 42201, "包含未知的面试考点")
        if topic.topic_key not in normalized:
            normalized.append(topic.topic_key)
    if not normalized:
        raise APIError(422, 42201, "请至少选择一个面试考点")

    notes = body.notes.strip()
    now = datetime.now(UTC)
    checklist = {
        "asked_topics": normalized,
        "notes": notes,
        "updated_at": now.isoformat(),
    }
    topic_labels = [TAXONOMY[key].topic_label for key in normalized]
    notes_text = notes or "用户没有补充面试复盘说明。"
    content_text = (
        f"本场真实面试实际考点：{'、'.join(topic_labels)}。"
        f"面试复盘说明：{notes_text}"
    )
    versions = list(
        (
            await db.scalars(
                select(MemorySource.version).where(
                    MemorySource.user_id == user.id,
                    MemorySource.source_type == "self_check",
                    MemorySource.ref_id == session.id,
                )
            )
        ).all()
    )
    await upsert_source(
        db,
        user_id=user.id,
        source_type="self_check",
        ref_id=session.id,
        version=max(versions, default=0) + 1,
        occurred_at=now,
        content_text=content_text,
    )
    session.post_checklist = checklist
    memory_job = await request_memory_recalculation(
        db,
        user.id,
        background_tasks=background_tasks,
    )
    await db.commit()
    return _success(
        request,
        {**checklist, "memory_job_id": str(memory_job.id)},
    )


@router.post("/sessions/{session_id}/turns/{turn_id}/answer")
async def submit_interview_answer(
    session_id: UUID,
    turn_id: UUID,
    body: InterviewAnswerBody,
    user: CurrentUser,
    db: Database,
) -> StreamingResponse:
    result = await answer_turn(
        db,
        session_id=session_id,
        turn_id=turn_id,
        user_id=user.id,
        answer_text=body.answer_text,
    )
    events = [_sse(result["event"], result)]
    if result.get("next_question"):
        events.append(
            _sse(
                "question",
                {
                    "turn_id": result["current_turn_id"],
                    "question_text": result["next_question"],
                },
            )
        )
    events.append(
        _sse(
            "done",
            {
                "current_turn_id": result.get("current_turn_id"),
                "session_complete": result.get("session_complete", False),
            },
        )
    )
    return StreamingResponse(iter(events), media_type="text/event-stream")


@router.post("/sessions/{session_id}/turns/{turn_id}/skip")
async def skip_interview_turn(
    session_id: UUID,
    turn_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    result = await skip_turn(
        db,
        session_id=session_id,
        turn_id=turn_id,
        user_id=user.id,
    )
    return _success(request, result)


@router.post("/sessions/{session_id}/finish")
async def finish_interview_session(
    session_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    result = await finish_session(
        db,
        session_id=session_id,
        user_id=user.id,
        background_tasks=background_tasks,
    )
    return _success(request, result)


@router.post("/turns/{turn_id}/retry/start")
async def start_interview_retry(
    turn_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    preferences = user.preferences if isinstance(user.preferences, dict) else {}
    config = preferences.get("_llm_config", {})
    profiles = config.get("profiles", []) if isinstance(config, dict) else []
    active_id = (
        config.get("active_profile_id", "default") if isinstance(config, dict) else "default"
    )
    has_custom = active_id != "default" and isinstance(profiles, list) and any(
        isinstance(profile, dict) and profile.get("id") == active_id for profile in profiles
    )
    provider = resolve_user_llm(user).provider if has_custom else None
    result = await start_retry_question(
        db, turn_id=turn_id, user_id=user.id, provider=provider
    )
    return _success(request, result)


@router.post("/turns/{turn_id}/retry/submit")
async def submit_interview_retry(
    turn_id: UUID,
    body: InterviewAnswerBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    result = await submit_retry_answer(
        db,
        turn_id=turn_id,
        user_id=user.id,
        answer_text=body.answer_text,
        background_tasks=background_tasks,
    )
    return _success(request, result)


@router.get("/question-bank")
async def list_question_bank(
    request: Request,
    _user: CurrentUser,
    db: Database,
    q: str | None = None,
    topic_key: str | None = None,
    role_category: str | None = None,
    domain_group: str | None = None,
    difficulty_level: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    if page < 1 or not 1 <= page_size <= 100:
        raise APIError(400, 40001, "分页参数无效")
    if difficulty_level is not None and difficulty_level not in {1, 2, 3}:
        raise APIError(400, 40001, "难度等级必须为 1、2 或 3")
    items, total = await search_question_bank(
        db,
        query_text=q,
        topic_key=topic_key,
        role_category=role_category,
        domain_group=domain_group,
        difficulty_level=difficulty_level,
        page=page,
        page_size=page_size,
    )
    return success_response(
        {"items": items, "total": total, "page": page, "page_size": page_size},
        request_id=request.state.request_id,
    )


@router.websocket("/sessions/{session_id}/voice-ws")
async def interview_voice_websocket(
    websocket: WebSocket,
    session_id: UUID,
    db: Database,
) -> None:
    token = websocket.query_params.get("access_token", "")
    try:
        claims = decode_token(token, expected_type="access")
        user_id = UUID(str(claims["sub"]))
        user = await db.get(User, user_id)
        if user is None:
            raise InvalidTokenError("unknown user")
        session_version, _ = _auth_metadata(user)
        if claims.get("ver") != session_version:
            raise InvalidTokenError("expired session")
        await get_owned_session(db, session_id=session_id, user_id=user.id)
    except (InvalidTokenError, ValueError, APIError):
        await websocket.close(code=1008)
        return

    provider = get_interview_speech_provider()
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive()
            if incoming["type"] == "websocket.disconnect":
                return
            raw_audio = incoming.get("bytes")
            if raw_audio:
                segments = await provider.transcribe(raw_audio, filename="voice-turn.wav")
                answer = " ".join(
                    segment.text for segment in segments if segment.speaker == "candidate"
                ).strip()
            else:
                try:
                    payload = json.loads(incoming.get("text") or "{}")
                except json.JSONDecodeError:
                    await websocket.send_json({"type": "error", "message": "语音消息格式无效"})
                    continue
                if payload.get("type") == "finish":
                    await websocket.send_json({"type": "closing"})
                    await websocket.close(code=1000)
                    return
                answer = str(payload.get("answer_text", "")).strip()
            if not answer:
                await websocket.send_json({"type": "error", "message": "没有识别到有效回答"})
                continue

            active = await db.scalar(
                select(InterviewTurn)
                .join(InterviewSession, InterviewTurn.session_id == InterviewSession.id)
                .where(
                    InterviewSession.id == session_id,
                    InterviewSession.user_id == user_id,
                    InterviewSession.status == "active",
                    InterviewTurn.evaluation_json.is_(None),
                )
                .order_by(InterviewTurn.turn_index)
                .limit(1)
            )
            if active is None:
                await websocket.send_json({"type": "error", "message": "本场面试已没有待答题目"})
                continue
            result = await answer_turn(
                db,
                session_id=session_id,
                turn_id=active.id,
                user_id=user_id,
                answer_text=answer,
            )
            await websocket.send_json({"type": "transcript", "text": answer})
            await websocket.send_json({"type": "interview_event", "data": result})
            spoken = result.get("question_text") or result.get("next_question")
            if spoken:
                wav_bytes = await provider.synthesize(spoken)
                await websocket.send_json(
                    {
                        "type": "audio",
                        "mime_type": "audio/wav",
                        "data": base64.b64encode(wav_bytes).decode("ascii"),
                    }
                )
    except WebSocketDisconnect:
        return
