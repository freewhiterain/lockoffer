from __future__ import annotations

import base64
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.v1.auth import CurrentUser, Database, _auth_metadata
from app.core.responses import APIError, success_response
from app.core.security import InvalidTokenError, decode_token
from app.models import InterviewSession, InterviewTurn, KnowledgeState, MemoryIssue, User
from app.providers.speech import SpeechProvider, create_speech_provider
from app.schemas.interviews import InterviewAnswerBody, InterviewSessionCreateBody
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

router = APIRouter()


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
            "recommended_topic": (
                recent_failure.report_json["weak_topics"][0]
                if recent_failure
                else (
                    {"topic_key": issues[0].topic_key, "label": issues[0].title} if issues else None
                )
            ),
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
    result = await start_retry_question(db, turn_id=turn_id, user_id=user.id)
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
