from datetime import UTC, datetime
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_token
from app.models import InterviewSession, InterviewTurn, User
from app.providers.embedding import MockEmbeddingProvider
from app.services.interview_engine.question_bank import upsert_question_bank_items

URL = "/api/v1/interviews/mistakes"


async def _user(db: AsyncSession) -> tuple[User, dict[str, str]]:
    user = User(email=f"{uuid4()}@example.com", password_hash="test", name="练习")
    db.add(user)
    await db.flush()
    token = create_token(str(user.id), token_type="access", settings=get_settings())
    return user, {"Authorization": f"Bearer {token}"}


async def _session(
    db: AsyncSession, user: User, kind: str = "mock_interview", **kwargs
) -> InterviewSession:
    session = InterviewSession(
        user_id=user.id,
        session_kind=kind,
        status=kwargs.pop("status", "completed"),
        completed_at=datetime.now(UTC),
        **kwargs,
    )
    db.add(session)
    await db.flush()
    return session


def _turn(session: InterviewSession, index: int = 1, **kwargs) -> InterviewTurn:
    return InterviewTurn(
        session_id=session.id,
        turn_index=index,
        quota_type="memory",
        topic_key=kwargs.pop("topic_key", "redis.persistence"),
        difficulty_level=2,
        question_text=f"问题 {index}，Redis 持久化该如何选择？",
        score=kwargs.pop("score", 50),
        answer_text=kwargs.pop("answer_text", "我的私人回答"),
        **kwargs,
    )


async def test_only_own_completed_answered_eligible_turns(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    owner, headers = await _user(db_session)
    other, _ = await _user(db_session)
    legacy = await _session(db_session, owner, "mock")
    current = await _session(db_session, owner)
    accepted = _turn(legacy, score=0)
    db_session.add_all(
        [
            accepted,
            _turn(current, 1, score=75),
            _turn(current, 2, score=None),
            _turn(current, 3, score=0, evaluation_json={"skipped": True}),
            _turn(current, 4, answer_text=None),
            _turn(current, 5, answer_text=" \t\n"),
            _turn(await _session(db_session, other)),
            _turn(await _session(db_session, owner, status="active")),
            _turn(await _session(db_session, owner, "other")),
            _turn(await _session(db_session, owner, report_json={"is_demo": True})),
            _turn(await _session(db_session, owner, blueprint_json={"demo_transcript": True})),
        ]
    )
    await db_session.commit()
    assert (await client.get(URL)).status_code == 401
    response = await client.get(URL, headers=headers)
    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["total"] == 1
    assert payload["counts"] == {"pending": 1, "needs_practice": 0, "passed": 0}
    (item,) = payload["items"]
    assert item["turn_id"] == str(accepted.id)
    assert item["session_kind"] == "mock_interview"
    assert "我的私人回答" not in response.text


async def test_audio_requires_real_recording_and_no_length_only_score(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    user, headers = await _user(db_session)
    audio = "real_audio_review"
    real = await _session(db_session, user, audio, report_json={"is_demo": False})
    evaluation = {"used_fallback": False, "blindspots": ["缺少对恢复时间的说明"]}
    accepted = _turn(real, evaluation_json=evaluation)
    db_session.add_all(
        [
            accepted,
            _turn(real, 2, evaluation_json={"used_fallback": True}),
            _turn(await _session(db_session, user, audio), evaluation_json=evaluation),
            _turn(
                await _session(db_session, user, audio, report_json={"is_demo": True}),
                evaluation_json=evaluation,
            ),
        ]
    )
    await db_session.commit()
    payload = (await client.get(URL, headers=headers)).json()["data"]
    (item,) = payload["items"]
    assert item["turn_id"] == str(accepted.id)
    assert item["improvements"] == evaluation["blindspots"]


async def test_empty_book_and_legacy_topic_without_valid_focused_practice(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    user, headers = await _user(db_session)
    empty = (await client.get(URL, headers=headers)).json()["data"]
    assert empty["items"] == []
    assert empty["total"] == 0
    assert empty["counts"] == {"pending": 0, "needs_practice": 0, "passed": 0}
    session = await _session(db_session, user)
    db_session.add(_turn(session, topic_key="unclassified", retry_score=88))
    await db_session.commit()
    (item,) = (await client.get(URL, headers=headers)).json()["data"]["items"]
    # An incomplete legacy result is neither a valid pass nor retryable.
    assert item["status"] == "needs_practice"
    assert item["action"] == {"method": "GET", "path": f"/api/v1/interviews/sessions/{session.id}"}
    assert (await client.get(item["action"]["path"], headers=headers)).status_code == 200


async def test_retry_results_change_actions_without_duplicating_the_turn(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    user, headers = await _user(db_session)
    session = await _session(db_session, user)
    turn = _turn(session, score=74, evaluation_json={"improvements": ["补充场景"]})
    db_session.add(turn)
    # A single weak answer has not reached the long-term memory review threshold.
    # Make the original question the only eligible bank item for this topic.
    await upsert_question_bank_items(
        db_session,
        [{"topic_key": turn.topic_key, "question_text": turn.question_text}],
        embedding_provider=MockEmbeddingProvider(),
    )
    _, other_headers = await _user(db_session)
    await db_session.commit()
    (pending,) = (await client.get(URL, headers=headers)).json()["data"]["items"]
    assert pending["status"] == "pending"
    assert pending["improvements"] == ["补充场景"]
    assert pending["action"]["path"] == f"/api/v1/interviews/turns/{turn.id}/retry/start"
    started = await client.post(pending["action"]["path"], headers=headers)
    assert started.status_code == 200
    assert started.json()["data"]["initial_question"] == turn.question_text
    submitted = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/submit",
        headers=headers,
        json={"answer_text": "我只会用 AOF。"},
    )
    assert submitted.status_code == 200
    payload = (await client.get(URL, headers=headers)).json()["data"]
    assert payload["total"] == 1
    assert payload["counts"]["needs_practice"] == 1
    (after,) = payload["items"]
    assert after["status"] == "needs_practice"
    assert after["retry_score"] == submitted.json()["data"]["comparison"]["retry_score"]
    assert after["improvements"] == turn.evaluation_json["retry_evaluation"]["improvements"]
    action = after["action"]
    assert action["path"] == "/api/v1/interviews/sessions"
    practice = await client.post(action["path"], json=action["body"], headers=headers)
    assert practice.status_code == 201
    (question,) = practice.json()["data"]["turns"]
    assert question["topic_key"] == turn.topic_key
    assert question["difficulty_level"] == turn.difficulty_level
    assert question["question_text"] != turn.question_text
    assert practice.json()["data"]["session"]["blueprint"]["coverage"]["bank_questions"] == 0

    other = await client.post(action["path"], json=action["body"], headers=other_headers)
    assert other.status_code == 201
    (fresh,) = other.json()["data"]["turns"]
    assert fresh["question_text"] == turn.question_text
    assert other.json()["data"]["session"]["blueprint"]["coverage"]["bank_questions"] == 1


async def test_filters_counts_and_stable_paging_including_empty_pages(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    user, headers = await _user(db_session)
    session = await _session(db_session, user)
    turns = [
        _turn(session, 1),
        _turn(session, 2, retry_score=75, retry_answer_text="已重答"),
        _turn(session, 3),
        _turn(session, 4, topic_key="beh.motivation", retry_score=74, retry_answer_text="已重答"),
    ]
    db_session.add_all(turns)
    await db_session.commit()
    params = {"topic_key": "redis.persistence", "status": "pending", "page_size": 1}
    for page, turn in [(1, turns[0]), (2, turns[2]), (3, None)]:
        response = await client.get(URL, params={**params, "page": page}, headers=headers)
        payload = response.json()["data"]
        assert payload["total"] == 2
        assert payload["counts"] == {"pending": 2, "passed": 1, "needs_practice": 0}
        assert [i["turn_id"] for i in payload["items"]] == ([str(turn.id)] if turn else [])
    passed = await client.get(URL + "?status=passed", headers=headers)
    (item,) = passed.json()["data"]["items"]
    assert item["status"] == "passed"
    assert item["action"] is None
    required = await client.get(URL + "?status=needs_practice", headers=headers)
    (item,) = required.json()["data"]["items"]
    assert item["action"]["body"]["interview_type"] == "hr"
    for query in ["page=0", "page_size=101", "status=unknown", "topic_key="]:
        assert (await client.get(f"{URL}?{query}", headers=headers)).status_code == 400
