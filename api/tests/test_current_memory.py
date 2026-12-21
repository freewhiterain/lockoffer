"""Exercise reads after the clock or active evidence changes without a projection job."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import event, inspect, select

from app.models import (
    Application,
    InterviewSession,
    JobDescription,
    KnowledgeState,
    MemoryObservation,
    Resume,
    User,
)
from app.services.interview_engine.audio_review import _update_memory
from app.services.memory_engine.current import current_states
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.review_queue import build_review_queue
from app.services.memory_engine.source import upsert_source

START = datetime(2026, 1, 1, 12, tzinfo=UTC)
DAY = timedelta(days=1)
TOPIC = "redis.persistence"


async def _answer(db, user, day, *, score=0, ref_id=None, version=1, start=START):
    return await upsert_source(
        db,
        user_id=user.id,
        source_type="real_interview",
        ref_id=ref_id or uuid4(),
        version=version,
        occurred_at=start + day * DAY,
        content_text=json.dumps(
            {
                "topic_key": TOPIC,
                "score_normalized": score,
                "difficulty_level": 3 if score else 1,
                "quote": "Redis 通过 AOF 日志重放写命令。",
            },
            ensure_ascii=False,
        ),
    )


async def _queue(db, user, at):
    return await build_review_queue(db, user_id=user.id, as_of=at, limit=6)


async def test_queue_rechecks_each_answer_at_the_inclusive_180_day_boundary(db_session, api_user):
    await _answer(db_session, api_user, 0)
    await _answer(db_session, api_user, 179)
    await recompute_user_memory(db_session, user_id=api_user.id, as_of=START + 179 * DAY)
    boundary = START + 180 * DAY
    (before,) = (await _queue(db_session, api_user, boundary))["items"]
    assert (before["status"], before["direct_evidence_weight_180d"]) == ("gap", 2)
    second = timedelta(seconds=1)
    (after,) = (await _queue(db_session, api_user, boundary + second))["items"]
    assert (after["status"], after["direct_evidence_weight_180d"]) == ("at_risk", 1)
    assert after["review_at"] == before["review_at"] == boundary
    assert (await _queue(db_session, api_user, boundary + 179 * DAY + second))["total"] == 0
    assert not db_session.dirty
    row = (
        await db_session.execute(
            select(KnowledgeState.status, KnowledgeState.direct_question_count_180d).where(
                KnowledgeState.user_id == api_user.id, KnowledgeState.topic_key == TOPIC
            )
        )
    ).one()
    assert tuple(row) == ("gap", 2)


async def test_queue_applies_forgetting_once_and_anchors_reviews_to_practice(db_session, api_user):
    for day in (0, 1):
        await _answer(db_session, api_user, day, score=1)
    await recompute_user_memory(db_session, user_id=api_user.id, as_of=START + DAY)
    (new,) = (await _queue(db_session, api_user, START + DAY))["items"]
    (idle,) = (await _queue(db_session, api_user, START + 120 * DAY))["items"]
    assert new["status"] == "proficient" and idle["status"] == "at_risk"
    assert new["mastery_score"] > idle["mastery_score"] > 50
    assert idle["review_at"] == new["review_at"] == START + 4 * DAY
    assert (await _queue(db_session, api_user, START + 120 * DAY))["items"] == [idle]
    assert (await _queue(db_session, api_user, START + DAY))["items"] == [new]


async def test_queue_retracts_superseded_and_deleted_evidence_before_rebuild(db_session, api_user):
    original = await _answer(db_session, api_user, 0)
    await recompute_user_memory(db_session, user_id=api_user.id, as_of=START)
    revised = await _answer(db_session, api_user, 1, ref_id=original.ref_id, version=2)
    assert (await _queue(db_session, api_user, START + DAY))["total"] == 0

    await observe_source(db_session, revised)
    (item,) = (await _queue(db_session, api_user, START + DAY))["items"]
    assert item["last_assessed_at"] == START + DAY
    assert item["direct_evidence_weight_180d"] == 1

    await db_session.delete(revised)
    await db_session.flush()
    assert (await _queue(db_session, api_user, START + DAY))["total"] == 0


async def test_queue_reads_only_current_users_latest_batches_without_text(db_session, api_user):
    other = User(name="他人", email="other@example.org", password_hash="unused")
    db_session.add(other)
    await db_session.flush()
    for day in (0, 1):
        source = await _answer(db_session, api_user, day)
        (row,) = await observe_source(db_session, source)
        # Preserve a previous cache generation and a mismatched owner to catch both joins.
        foreign = await _answer(db_session, other, day)
        for owner, origin, version, digest in [
            (api_user, source, "old", row.input_hash),
            (api_user, source, row.observer_version, "0" * 64),
            (api_user, foreign, "old", "0" * 64),
            (other, source, "old", "0" * 64),
        ]:
            db_session.add(
                MemoryObservation(
                    user_id=owner.id,
                    source_id=origin.id,
                    input_hash=digest,
                    observer_version=version,
                    topic_key=row.topic_key,
                    topic_label=row.topic_label,
                    domain_group=row.domain_group,
                    observation_type="answer_eval",
                    score_normalized=1,
                    quote=row.quote,
                    observed_at=row.observed_at,
                    created_at=row.created_at - DAY,
                )
            )
    await db_session.flush()
    statements = []

    def capture(_conn, _cursor, statement, *_args):
        statements.append(statement)

    connection = db_session.bind.sync_connection
    event.listen(connection, "before_cursor_execute", capture)
    try:
        (item,) = (await _queue(db_session, api_user, START + DAY))["items"]
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    assert (item["status"], item["direct_evidence_weight_180d"]) == ("gap", 2)
    assert len(statements) <= 3
    assert all(sql.startswith("SELECT") for sql in statements)
    assert all(
        "content_text" not in sql and "memory_observations.quote" not in sql for sql in statements
    )
    assert (await _queue(db_session, other, START + DAY))["total"] == 0


async def test_current_states_replay_every_turn_only_after_it_happens(db_session, api_user):
    session_id = uuid4()
    answer = {"topic_key": TOPIC, "score_normalized": 0, "quote": "Redis AOF"}
    retry = {**answer, "retry_submitted_at": (START + DAY).isoformat()}
    source = await upsert_source(
        db_session,
        user_id=api_user.id,
        source_type="mock_interview",
        ref_id=session_id,
        version=1,
        occurred_at=START,
        content_text=json.dumps({"session_id": str(session_id), "observations": [answer, retry]}),
    )
    await observe_source(db_session, source)
    assert await current_states(db_session, user_id=api_user.id, as_of=START - DAY) == []
    (first,) = (await _queue(db_session, api_user, START))["items"]
    assert first["direct_evidence_weight_180d"] == 0.8
    states = await current_states(db_session, user_id=api_user.id, as_of=START + DAY)
    assert all(inspect(state).transient for state in states)
    topic = next(state for state in states if state.topic_key == TOPIC)
    assert (topic.status, topic.direct_question_count_180d) == ("gap", 1.6)


async def test_demo_states_are_returned_as_copies_without_replaying_seed_quotes(
    db_session, api_user
):
    source = await _answer(db_session, api_user, 0)
    (row,) = await observe_source(db_session, source)
    row.observer_version = "demo-v1"
    seed = KnowledgeState(
        user_id=api_user.id,
        topic_key=TOPIC,
        topic_label=row.topic_label,
        domain_group=row.domain_group,
        status="mastered",
        mastery_score=92,
        prob_below_threshold=0.01,
    )
    db_session.add(seed)
    await db_session.flush()
    (state,) = await current_states(db_session, user_id=api_user.id, as_of=START)
    assert inspect(state).transient and state is not seed
    assert (state.status, state.mastery_score) == ("mastered", 92)


async def test_dashboard_and_interviews_agree_with_the_queue_without_a_rebuild(
    db_session, api_user, client
):
    now = datetime.now(UTC)
    start = now - 120 * DAY
    sources = [await _answer(db_session, api_user, day, start=start, score=1) for day in (0, 1)]
    await recompute_user_memory(db_session, user_id=api_user.id, as_of=start + DAY)
    (item,) = (await _queue(db_session, api_user, now))["items"]
    assert item["status"] == "at_risk"

    async def get(path):
        response = await client.get(f"/api/v1/{path}")
        assert response.status_code == 200
        return response.json()["data"]

    graph = await get("dashboard/graph")
    assert graph["summary"]["at_risk"] == 1
    node = next(node["data"] for node in graph["nodes"] if node["id"] == TOPIC)
    detail = (await get(f"dashboard/graph/node/{TOPIC}"))["state"]
    assert node["status"] == detail["status"] == item["status"]
    assert node["score"] == detail["mastery_score"] == item["mastery_score"]
    assert node["confidence"] == detail["confidence"]
    assert datetime.fromisoformat(detail["next_review_at"]) == item["review_at"]
    overview = await get("dashboard/overview")
    assert f"目前薄弱（{node['score']} 分）" in overview["headline"]["title"]
    assert (await get("interviews"))["memory_summary"]["at_risk_topics"] == 1

    for source in sources:
        await db_session.delete(source)
    await db_session.flush()
    assert (await get("dashboard/graph"))["nodes"] == []
    assert (await client.get(f"/api/v1/dashboard/graph/node/{TOPIC}")).status_code == 404
    assert (await get("dashboard/overview"))["headline"]["primary_cta"]["href"] == "/interviews"
    assert (await get("interviews"))["memory_summary"]["assessed_topics"] == 0


async def test_graph_node_only_links_evidence_from_current_batches(db_session, api_user, client):
    now = datetime.now(UTC)
    resume = Resume(user_id=api_user.id, title="新版简历", content_json={}, style_config={})
    db_session.add(resume)
    await db_session.flush()
    claim = await upsert_source(
        db_session,
        user_id=api_user.id,
        source_type="resume_claim",
        ref_id=resume.id,
        version=1,
        occurred_at=now,
        content_text="熟悉 MySQL 索引与回表",
    )
    answer = await _answer(db_session, api_user, -1, start=now)
    await recompute_user_memory(db_session, user_id=api_user.id, as_of=now)
    (current,) = await observe_source(db_session, answer)
    for origin in (answer, claim):
        db_session.add(
            MemoryObservation(
                user_id=api_user.id,
                source_id=origin.id,
                input_hash="1" * 64,
                observer_version="old",
                topic_key=TOPIC,
                topic_label=current.topic_label,
                domain_group=current.domain_group,
                observation_type="answer_eval" if origin is answer else "resume_claim",
                score_normalized=1,
                quote="过时的证据",
                observed_at=now,
                created_at=current.created_at - DAY,
            )
        )
    await db_session.flush()
    node = (await client.get(f"/api/v1/dashboard/graph/node/{TOPIC}")).json()["data"]
    assert [row["id"] for row in node["recent_observations"]] == [str(current.id)]
    assert [row["score"] for row in node["score_history"]] == [0]
    assert node["related_resumes"] == []


async def _old_gap(db, user):
    start = datetime.now(UTC) - 183 * DAY
    for day in (0, 1):
        await _answer(db, user, day, start=start)
    await recompute_user_memory(db, user_id=user.id, as_of=start + DAY)
    assert (
        await db.scalar(
            select(KnowledgeState.status).where(
                KnowledgeState.user_id == user.id, KnowledgeState.topic_key == TOPIC
            )
        )
        == "gap"
    )


async def test_interview_and_sprint_drop_expired_gaps_and_pick_up_new_answers(
    db_session, api_user, client
):
    await _old_gap(db_session, api_user)
    job = JobDescription(
        user_id=api_user.id,
        title="后端工程师",
        company="测试公司",
        role_category="backend",
        raw_text="后端工程师",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=api_user.id, job_id=job.id, stage="interview_1")
    db_session.add(application)
    await db_session.flush()

    async def generate():
        practice = await client.post(
            "/api/v1/interviews/sessions",
            json={"application_id": str(application.id), "total_questions": 1},
        )
        assert practice.status_code == 201
        (turn,) = practice.json()["data"]["turns"]
        sprint = await client.post(f"/api/v1/sprint/{application.id}/generate")
        assert sprint.status_code == 200
        return turn, sprint.json()["data"]["content"]["rescue_cards"]

    turn, cards = await generate()
    assert turn["quota_type"] != "memory" and not cards
    new = await _answer(db_session, api_user, -1, start=datetime.now(UTC))
    await observe_source(db_session, new)
    turn, (card,) = await generate()
    assert (turn["quota_type"], turn["topic_key"]) == ("memory", TOPIC)
    assert (card["topic_key"], card["status"]) == (TOPIC, "at_risk")


async def test_recording_compares_against_current_status_before_rebuilding(db_session, api_user):
    await _old_gap(db_session, api_user)
    session = InterviewSession(
        user_id=api_user.id, session_kind="real_audio_review", status="completed"
    )
    db_session.add(session)
    await db_session.flush()
    evidence = {"topic_key": TOPIC, "score_normalized": 0, "quote": "Redis 持久化"}
    (change,) = await _update_memory(db_session, session, [], [evidence])
    assert (change.before, change.after) == ("unassessed", "at_risk")
