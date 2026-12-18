from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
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
from app.providers.speech import MockSpeechProvider, SpeechProvider, create_speech_provider
from app.schemas.interviews import (
    InterviewAnswerBody,
    InterviewSessionCreateBody,
    InterviewTurnAnswerBody,
)
from app.schemas.question_search import (
    CandidateContribution,
    CandidateFeedback,
    Feedback,
    QuestionDiscovery,
)
from app.schemas.reviews import AudioReviewReport, PostInterviewChecklistBody
from app.services.interview_engine.candidate_store import (
    personal_inventory,
    set_contribution,
    set_feedback,
)
from app.services.interview_engine.discovery import discover_questions
from app.services.interview_engine.mistakes import MistakeStatus, list_mistakes
from app.services.interview_engine.practice_report import PracticeReport, build_practice_report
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


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def get_interview_speech_provider() -> SpeechProvider:
    return create_speech_provider()


def _session_summary(session: InterviewSession) -> dict[str, Any]:
    return {
        "id": str(session.id),
        "session_kind": session.source_kind,
        "is_demo": (session.report_json or {}).get("is_demo") is True,
        "status": session.status,
        "interview_type": session.interview_type,
        "total_score": session.total_score,
        "verdict": session.verdict,
        "created_at": session.created_at,
        "completed_at": session.completed_at,
    }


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
                .order_by(
                    InterviewSession.created_at.desc().nullslast(), InterviewSession.id.desc()
                )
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
    latest = next((item for item in sessions if item.status == "active"), None)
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
                        raw_topic.get("label") or (topic_meta.topic_label if topic_meta else key)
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
                {"id": str(latest.id), "status": latest.status} if latest else None
            ),
            "recommended_topic": _format_recommended_topic(),
            "sessions": [_session_summary(session) for session in sessions],
        },
    )


@router.get("/mistakes")
async def interview_mistakes(
    request: Request,
    user: CurrentUser,
    db: Database,
    status: MistakeStatus | None = None,
    topic_key: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    """个人错题本。counts 按考点统计各二刷状态，total 为当前筛选命中数。"""
    data = await list_mistakes(
        db, user_id=user.id, status=status, topic_key=topic_key, page=page, page_size=page_size
    )
    return _success(request, data)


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
                .order_by(
                    InterviewSession.created_at.desc().nullslast(), InterviewSession.id.desc()
                )
            )
        ).all()
    )
    return _success(
        request,
        {
            "items": [_session_summary(session) for session in sessions],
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
    stored = session.report_json
    if "overall_score" in stored and "speech_stats" in stored:
        model = PracticeReport if "turn_count" in stored else AudioReviewReport
        report = model.model_validate(stored)
    else:
        turns = await load_session_turns(db, session.id)
        report = await build_practice_report(db, session, turns)
    return _success(
        request,
        {
            "session": {
                **_session_summary(session),
                "application_id": str(session.application_id) if session.application_id else None,
                "job_id": str(session.job_id) if session.job_id else None,
                "resume_id": str(session.resume_id) if session.resume_id else None,
            },
            "source_reliability": (
                0.0
                if report.is_demo
                else 1.0
                if session.session_kind == "real_audio_review"
                else 0.8
            ),
            "report": report.model_dump(mode="json", exclude_unset=True),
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

    if (session.report_json or {}).get("is_demo"):
        raise APIError(409, 40901, "演示录音不写入真实面试记忆")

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
    content_text = f"本场真实面试实际考点：{'、'.join(topic_labels)}。面试复盘说明：{notes_text}"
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
    body: InterviewTurnAnswerBody,
    user: CurrentUser,
    db: Database,
) -> StreamingResponse:
    result = await answer_turn(
        db,
        session_id=session_id,
        turn_id=turn_id,
        user_id=user.id,
        answer_text=body.answer_text,
        expected_followup_index=body.expected_followup_index,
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
    has_custom = (
        active_id != "default"
        and isinstance(profiles, list)
        and any(
            isinstance(profile, dict) and profile.get("id") == active_id for profile in profiles
        )
    )
    provider = resolve_user_llm(user).provider if has_custom else None
    result = await start_retry_question(db, turn_id=turn_id, user_id=user.id, provider=provider)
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


@router.post("/question-bank/discover")
async def discover_role_questions(
    body: QuestionDiscovery,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    """按岗位找题，本地缺题时可选择联网补充个人练习题。"""
    result = await discover_questions(db, user_id=user.id, body=body)
    await db.commit()
    return _success(request, result.model_dump(mode="json", exclude_none=False))


@router.get("/question-bank/candidates")
async def my_candidates(
    request: Request,
    user: CurrentUser,
    db: Database,
    feedback: Feedback | None = None,
    shared_only: bool = False,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    """查看个人联网题库，包括曾经隐藏和贡献过的题。"""
    data = await personal_inventory(
        db,
        user_id=user.id,
        feedback=feedback,
        shared_only=shared_only,
        page=page,
        page_size=page_size,
    )
    return _success(request, data)


@router.put("/question-bank/candidates/{candidate_id}/contribution")
async def contribute_candidate(
    candidate_id: UUID,
    body: CandidateContribution,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    """单独授权汇总当前评价。撤回不删除个人评价和已独立编写的正式题。"""
    row = await set_contribution(
        db, user_id=user.id, candidate_id=candidate_id, enabled=body.enabled
    )
    await db.commit()
    return _success(request, {"source_id": str(row.id), "shared": row.shared_at is not None})


@router.put("/question-bank/candidates/{candidate_id}/feedback")
async def rate_candidate(
    candidate_id: UUID,
    body: CandidateFeedback,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    """默认私有，传 null 撤销。修改或撤销时一并撤回之前的贡献。"""
    row = await set_feedback(db, user_id=user.id, candidate_id=candidate_id, feedback=body.feedback)
    if row is None:
        raise APIError(404, 40401, "候选题不存在")
    await db.commit()
    return _success(request, {"source_id": str(row.id), "feedback": row.feedback})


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
    if not 1 <= page <= 1_000_000 or not 1 <= page_size <= 100:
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


async def _voice_user(db: Database, token: str, session_id: UUID) -> UUID:
    claims = decode_token(token, expected_type="access")
    user_id = UUID(str(claims["sub"]))
    user = await db.get(User, user_id)
    if user is None:
        raise InvalidTokenError("unknown user")
    session_version, _ = _auth_metadata(user)
    if claims.get("ver") != session_version:
        raise InvalidTokenError("expired session")
    await get_owned_session(db, session_id=session_id, user_id=user.id)
    return user_id


@dataclass(frozen=True)
class _VoiceAnswer:
    text: str
    audio_seconds: int | None = None
    demo: bool = False


def _text_answer(text: str) -> _VoiceAnswer | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise APIError(400, 40001, "语音消息格式无效") from exc
    if not isinstance(payload, dict):
        raise APIError(400, 40001, "语音消息格式无效")
    if payload.get("type") == "finish":
        return None
    answer = payload.get("answer_text", "")
    if not isinstance(answer, str):
        raise APIError(400, 40001, "语音消息格式无效")
    return _VoiceAnswer(answer.strip())


async def _voice_answer(incoming: dict[str, Any], provider: SpeechProvider) -> _VoiceAnswer | None:
    """None is the client's explicit finish command."""
    raw_audio = incoming.get("bytes")
    if not raw_audio:
        return _text_answer(incoming.get("text") or "{}")

    try:
        segments = await provider.transcribe(raw_audio, filename="voice-turn.wav")
    except Exception as exc:
        raise APIError(503, 50302, "语音识别暂不可用，请重试或输入文字") from exc
    spoken = [s for s in segments if s.speaker == "candidate" and s.text.strip()]
    demo = isinstance(provider, MockSpeechProvider)
    duration = None
    if spoken and not demo and all(s.end_seconds > s.start_seconds for s in spoken):
        duration = max(1, round(sum(s.end_seconds - s.start_seconds for s in spoken)))
    return _VoiceAnswer(" ".join(s.text for s in spoken).strip(), duration, demo)


async def _submit_voice_answer(
    db: Database, session_id: UUID, user_id: UUID, answer: _VoiceAnswer
) -> dict[str, Any]:
    if len(answer.text) > 10000:
        raise APIError(422, 42201, "单次回答不能超过 10000 字")
    if not answer.text:
        raise APIError(422, 42201, "没有识别到有效回答")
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
        raise APIError(409, 40901, "本场面试已没有待答题目")
    return await answer_turn(
        db,
        session_id=session_id,
        turn_id=active.id,
        user_id=user_id,
        answer_text=answer.text,
        expected_followup_index=len(active.followups_json or []),
        audio_seconds=answer.audio_seconds,
        demo_transcript=answer.demo,
    )


async def _send_voice_result(
    websocket: WebSocket, provider: SpeechProvider, text: str, result: dict[str, Any]
) -> None:
    await websocket.send_json({"type": "transcript", "text": text})
    await websocket.send_json({"type": "interview_event", "data": result})
    spoken = result.get("question_text") or result.get("next_question")
    if spoken:
        # The answer was committed before playback. A failed readout must not invite a retry.
        try:
            wav_bytes = await provider.synthesize(spoken)
            if not wav_bytes:
                raise ValueError("empty voice response")
        except Exception:
            await websocket.send_json(
                {"type": "error", "message": "回答已保存，朗读暂不可用，请查看文字题目"}
            )
            return
        await websocket.send_json(
            {
                "type": "audio",
                "mime_type": "audio/wav",
                "data": base64.b64encode(wav_bytes).decode("ascii"),
            }
        )


@router.websocket("/sessions/{session_id}/voice-ws")
async def interview_voice_websocket(
    websocket: WebSocket,
    session_id: UUID,
    db: Database,
) -> None:
    try:
        user_id = await _voice_user(db, websocket.query_params.get("access_token", ""), session_id)
    except (InvalidTokenError, ValueError, APIError):
        await websocket.close(code=1008)
        return

    # Release the read transaction while the user thinks or records their first answer.
    await db.rollback()
    provider = get_interview_speech_provider()
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive()
            if incoming["type"] == "websocket.disconnect":
                return
            try:
                answer = await _voice_answer(incoming, provider)
                if answer is None:
                    await websocket.send_json({"type": "closing"})
                    await websocket.close(code=1000)
                    return
                result = await _submit_voice_answer(db, session_id, user_id, answer)
            except APIError as exc:
                await db.rollback()
                await websocket.send_json({"type": "error", "message": exc.message})
                continue
            await _send_voice_result(websocket, provider, answer.text, result)
    except WebSocketDisconnect:
        return
