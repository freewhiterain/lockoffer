"""Drive the ASGI WebSocket endpoint on the same loop as the test database."""

import json
from urllib.parse import urlencode
from uuid import UUID

import pytest
from httpx import ReadTimeout

from app.api.v1 import interviews
from app.core.responses import APIError
from app.core.security import create_token
from app.main import app
from app.models import InterviewTurn, User
from app.providers.speech import TranscriptSegment

ANSWER = (
    "先对缓存命中率和查询耗时做基线测量，再用联合索引减少回表，"
    "最后对比高峰期的延迟和吞吐量，确认优化没有引入更多慢查询并记录回滚条件。"
)
FINISH = '{"type":"finish"}'


@pytest.fixture
async def practice(client, db_session):
    user = User(email="voice@example.org", password_hash="unused", name="小林")
    db_session.add(user)
    await db_session.flush()
    token = create_token(str(user.id), token_type="access")
    client.headers["Authorization"] = f"Bearer {token}"
    response = await client.post(
        "/api/v1/interviews/sessions", json={"mode": "voice", "total_questions": 2}
    )
    assert response.status_code == 201
    snapshot = response.json()["data"]
    path = "/api/v1/interviews/sessions/" + snapshot["session"]["id"]
    return path, token, snapshot


async def _exchange(practice, *frames):
    path, token, _ = practice
    inputs = iter(frames)
    sent = []
    connected = False

    async def receive():
        nonlocal connected
        if not connected:
            connected = True
            return {"type": "websocket.connect"}
        frame = next(inputs, None)
        if frame is None:
            return {"type": "websocket.disconnect", "code": 1001}
        key = "bytes" if isinstance(frame, bytes) else "text"
        return {"type": "websocket.receive", key: frame}

    async def send(event):
        if event["type"] == "websocket.send":
            sent.append(json.loads(event["text"]))
        else:
            sent.append(event)

    scope = {
        "type": "websocket",
        "scheme": "ws",
        "path": f"{path}/voice-ws",
        "headers": [],
        "query_string": urlencode({"access_token": token}).encode(),
    }
    await app(scope, receive, send)
    assert sent[0]["type"] == "websocket.accept"
    return sent[1:]


async def _current(client, practice):
    response = await client.get(practice[0])
    assert response.status_code == 200
    return response.json()["data"]


@pytest.mark.parametrize("frame", ["{", "[]", "null", '{"answer_text":null}', '{"answer_text":9}'])
async def test_invalid_message_recovers_and_accepts_close(client, practice, frame):
    error, closing, close = await _exchange(practice, frame, FINISH)
    assert error == {"type": "error", "message": "语音消息格式无效"}
    assert closing["type"] == "closing"
    assert close["type"] == "websocket.close" and close["code"] == 1000
    assert await _current(client, practice) == practice[2]


async def test_invalid_answers_and_disconnect_leave_current_question_in_place(client, practice):
    frames = [json.dumps({"answer_text": text}) for text in ("  ", "长" * 10001)]
    empty, long = await _exchange(practice, *frames)
    assert empty["type"] == long["type"] == "error"
    assert "有效回答" in empty["message"] and "10000" in long["message"]
    assert await _current(client, practice) == practice[2]


async def test_ended_session_rejects_answer_without_writing(client, practice):
    assert (await client.post(f"{practice[0]}/finish")).status_code == 200
    original = await _current(client, practice)
    (error,) = await _exchange(practice, json.dumps({"answer_text": ANSWER}))
    assert error["type"] == "error" and "没有待答题目" in error["message"]
    assert await _current(client, practice) == original


class VoiceProvider:
    async def transcribe(self, audio, *, filename):
        if audio == b"offline":
            raise ReadTimeout("private recognition details")
        return [
            TranscriptSegment(start_seconds=0, end_seconds=1, speaker="interviewer", text="回答"),
            TranscriptSegment(start_seconds=1, end_seconds=5.2, speaker="candidate", text=ANSWER),
        ]

    async def synthesize(self, text):
        return b"RIFF"


async def test_recognition_failure_allows_retry_without_skipping_a_turn(
    client, db_session, practice, monkeypatch
):
    monkeypatch.setattr(interviews, "get_interview_speech_provider", VoiceProvider)
    error, transcript, result, audio = await _exchange(practice, b"offline", b"retry")
    assert error["type"] == "error" and "识别" in error["message"]
    assert "private" not in error["message"]
    assert transcript == {"type": "transcript", "text": ANSWER}
    assert result["type"] == "interview_event" and result["data"]["event"] == "turn_complete"
    assert audio["type"] == "audio" and audio["data"] == "UklGRg=="
    first, second = practice[2]["turns"]
    assert (await _current(client, practice))["current_turn_id"] == second["id"]
    saved = await db_session.get(InterviewTurn, UUID(first["id"]), populate_existing=True)
    assert saved.audio_duration_sec == 4 and saved.answer_text == ANSWER


async def test_tts_failure_preserves_committed_answer_and_text_question(
    client, practice, monkeypatch
):
    class NoPlayback(VoiceProvider):
        async def synthesize(self, text):
            raise TimeoutError("private synthesis details")

    monkeypatch.setattr(interviews, "get_interview_speech_provider", NoPlayback)
    transcript, event, warning, closing, close = await _exchange(
        practice, json.dumps({"answer_text": ANSWER}), FINISH
    )
    assert transcript["text"] == ANSWER
    assert event["type"] == "interview_event" and event["data"]["next_question"]
    assert warning["type"] == "error" and "朗读" in warning["message"]
    assert "private" not in warning["message"]
    assert closing["type"] == "closing" and close["code"] == 1000
    snapshot = await _current(client, practice)
    first, second = snapshot["turns"]
    assert first["answer_text"] == ANSWER and first["score"] is not None
    assert second["answer_text"] is None and second["id"] == snapshot["current_turn_id"]


async def test_rejected_turn_rolls_back_partial_changes_and_can_be_answered(
    client, practice, monkeypatch
):
    submit = interviews.answer_turn

    async def reject(db, **kwargs):
        turn = await db.get(InterviewTurn, kwargs["turn_id"])
        turn.answer_text = "未能提交"
        await db.flush()
        raise APIError(409, 40901, "请重新回答")

    monkeypatch.setattr(interviews, "answer_turn", reject)
    (error,) = await _exchange(practice, json.dumps({"answer_text": ANSWER}))
    assert error == {"type": "error", "message": "请重新回答"}
    assert await _current(client, practice) == practice[2]
    monkeypatch.setattr(interviews, "answer_turn", submit)
    monkeypatch.setattr(interviews, "get_interview_speech_provider", VoiceProvider)
    events = await _exchange(practice, json.dumps({"answer_text": ANSWER}))
    assert events[1]["data"]["turn_id"] == practice[2]["turns"][0]["id"]


async def test_no_candidate_speech_does_not_advance_the_session(client, practice, monkeypatch):
    class InterviewerOnly(VoiceProvider):
        async def transcribe(self, audio, *, filename):
            return [
                TranscriptSegment(
                    start_seconds=0, end_seconds=2, speaker="interviewer", text="提问"
                )
            ]

    monkeypatch.setattr(interviews, "get_interview_speech_provider", InterviewerOnly)
    (error,) = await _exchange(practice, b"no candidate")
    assert error["type"] == "error" and "有效回答" in error["message"]
    assert await _current(client, practice) == practice[2]


async def test_short_response_gets_followup_on_same_turn(client, practice, monkeypatch):
    monkeypatch.setattr(interviews, "get_interview_speech_provider", VoiceProvider)
    transcript, event, audio = await _exchange(practice, json.dumps({"answer_text": "优化缓存"}))
    assert transcript["text"] == "优化缓存" and audio["type"] == "audio"
    assert event["data"]["event"] == "followup" and event["data"]["question_text"]
    snapshot = await _current(client, practice)
    assert snapshot["current_turn_id"] == practice[2]["current_turn_id"]
    assert snapshot["turns"][0]["score"] is None
