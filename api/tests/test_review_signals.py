from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models import (
    Application,
    ChatThread,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    MemoryIssue,
    User,
)
from app.services.chat_context import memory_context
from app.services.interview_engine.review_signals import recent_misses

TOPIC = "redis.persistence"
OTHER = "mysql.index"
NOW = datetime.now(UTC)


async def _session(db, user, *, days=1, score=34, kind="mock_interview", **kwargs):
    at = NOW - timedelta(days=days)
    row = InterviewSession(
        user_id=user.id,
        session_kind=kind,
        status=kwargs.pop("status", "completed"),
        created_at=at,
        completed_at=at,
        total_score=score,
        report_json=kwargs.pop("report_json", {"weak_topics": [{"topic_key": TOPIC}]}),
        **kwargs,
    )
    db.add(row)
    await db.flush()
    return row


def _turn(session, *, index=1, topic=TOPIC, score=34, **kwargs):
    return InterviewTurn(
        session_id=session.id,
        turn_index=index,
        quota_type="memory",
        topic_key=topic,
        difficulty_level=2,
        question_text="你如何验证恢复后的数据？",
        answer_text=kwargs.pop("answer_text", "我会验证恢复时间。"),
        score=score,
        **kwargs,
    )


async def _latest_interview(db, user):
    context = await memory_context(db, user=user, thread=ChatThread(user_id=user.id))
    return context.get("latest_interview")


async def _home(client):
    response = await client.get("/api/v1/interviews")
    assert response.status_code == 200
    return response.json()["data"]


@pytest.mark.parametrize(
    ("session_args", "turn_args"),
    [
        ({"report_json": {"is_demo": True}}, {}),
        ({"report_json": {"answered_count": 0}}, {"score": 0}),
        ({"blueprint_json": {"demo_transcript": True}}, {}),
        ({"status": "active"}, {}),
        ({"kind": "real_audio_review"}, {"evaluation_json": {"used_fallback": False}}),
        (
            {"kind": "real_audio_review", "report_json": {"is_demo": False}},
            {"evaluation_json": {"used_fallback": True}},
        ),
        ({}, {"evaluation_json": {"skipped": True}, "score": 0}),
        ({}, {"evaluation_json": {"provisional": True}}),
        ({}, {"answer_text": " "}),
        ({}, {"topic": "unclassified"}),
    ],
)
async def test_unreliable_scores_never_become_practice_advice(
    client, db_session, api_user, session_args, turn_args
):
    row = await _session(db_session, api_user, **session_args)
    db_session.add(_turn(row, **turn_args))
    await db_session.commit()
    assert await _latest_interview(db_session, api_user) is None
    assert (await _home(client))["recommended_topic"] is None


async def test_weak_topics_use_effective_scores_without_changing_original_report(
    client, db_session, api_user
):
    row = await _session(db_session, api_user, score=60)
    db_session.add_all(
        [
            _turn(row, score=12, retry_score=75, retry_answer_text="已补充完整回答"),
            _turn(row, index=2, topic=OTHER, score=90),
            _turn(row, index=3, topic="kafka.idempotency", score=75),
        ]
    )
    await db_session.commit()
    assert await _latest_interview(db_session, api_user) == {
        "total_score": 60,
        "weak_topics": [],
    }
    assert (await _home(client))["recommended_topic"] is None
    await db_session.refresh(row)
    assert row.report_json == {"weak_topics": [{"topic_key": TOPIC}]}
    book = (await client.get("/api/v1/interviews/mistakes")).json()["data"]
    assert book["counts"]["passed"] == 1


@pytest.mark.parametrize(
    ("kind", "report", "estimated_grade", "valid_grade"),
    [
        (
            "mock_interview",
            {"answered_count": 2, "has_provisional_grades": True},
            {"provisional": True},
            {"used_fallback": True},
        ),
        ("mock", {}, {"provisional": True}, {"used_fallback": True}),
        (
            "real_audio_review",
            {"is_demo": False, "turns": [{"used_fallback": True}, {"used_fallback": False}]},
            {"used_fallback": True},
            {"used_fallback": False},
        ),
        (
            "real_audio_review",
            {"is_demo": False},
            {"used_fallback": True},
            {"used_fallback": False},
        ),
    ],
)
async def test_chat_excludes_mixed_estimates_but_keeps_verified_attempts_for_review(
    db_session, api_user, kind, report, estimated_grade, valid_grade
):
    mixed = await _session(db_session, api_user, kind=kind, score=51, report_json=report)
    db_session.add_all(
        [
            _turn(mixed, index=1, score=48, evaluation_json=estimated_grade),
            _turn(mixed, index=2, topic=OTHER, score=54, evaluation_json=valid_grade),
        ]
    )
    await db_session.commit()
    assert await _latest_interview(db_session, api_user) is None
    assert await recent_misses(db_session, user_id=api_user.id) == [(OTHER, 54)]

    legacy = await _session(db_session, api_user, days=3, score=0, report_json={})
    db_session.add(_turn(legacy, score=0))
    await db_session.commit()
    assert await _latest_interview(db_session, api_user) == {
        "total_score": 0,
        "weak_topics": [TOPIC],
    }
    await db_session.refresh(mixed)
    assert mixed.report_json == report and mixed.total_score == 51


async def test_recent_weak_topics_rank_the_latest_valid_answer_for_each_topic(
    client, db_session, api_user
):
    row = await _session(db_session, api_user)
    db_session.add_all(
        [
            _turn(row, score=30),
            _turn(row, index=2, score=78),
            _turn(row, index=3, score=0, evaluation_json={"skipped": True}),
            _turn(row, index=4, score=21, topic=OTHER, retry_score=90, retry_answer_text=" "),
            _turn(
                row,
                index=5,
                score=10,
                topic="kafka.idempotency",
                retry_score=74,
                retry_answer_text="恢复方案还不够完整",
            ),
        ]
    )
    await db_session.commit()
    latest = await _latest_interview(db_session, api_user)
    assert latest["weak_topics"] == [OTHER, "kafka.idempotency"]
    assert (await _home(client))["recommended_topic"]["topic_key"] == OTHER


async def test_later_answer_or_old_question_retried_today_replaces_an_earlier_miss(
    client, db_session, api_user
):
    old = await _session(db_session, api_user, days=4)
    middle = await _session(db_session, api_user, days=3)
    db_session.add_all(
        [
            _turn(
                old,
                retry_score=84,
                retry_answer_text="补全验证步骤",
                evaluation_json={"retry_submitted_at": NOW.isoformat()},
            ),
            _turn(middle),
            _turn(middle, index=2, topic=OTHER),
        ]
    )
    await db_session.commit()
    latest = await _latest_interview(db_session, api_user)
    assert latest["weak_topics"] == [OTHER]
    assert (await _home(client))["recommended_topic"]["topic_key"] == OTHER
    fresh = await _session(db_session, api_user, days=1, score=90, report_json={})
    db_session.add(_turn(fresh, topic=OTHER, score=90))
    await db_session.commit()
    assert (await _home(client))["recommended_topic"] is None


async def test_audio_evidence_is_scoped_and_malformed_retry_dates_are_safe(
    client, db_session, api_user
):
    other = User(name="其他", email="other@example.org", password_hash="unused")
    db_session.add(other)
    await db_session.flush()
    row = await _session(
        db_session, api_user, kind="real_audio_review", report_json={"is_demo": False}
    )
    db_session.add_all(
        [
            _turn(
                row,
                topic=OTHER,
                retry_score=55,
                retry_answer_text="分两步操作。",
                evaluation_json={"used_fallback": False, "retry_submitted_at": "not a date"},
            ),
            _turn(await _session(db_session, other, days=0), score=4),
            _turn(await _session(db_session, api_user, days=181), score=7),
        ]
    )
    await db_session.commit()
    assert (await _home(client))["recommended_topic"]["topic_key"] == OTHER
    assert (await _latest_interview(db_session, api_user))["weak_topics"] == [OTHER]


async def test_practice_advice_uses_severity_for_open_issues_only(client, db_session, api_user):
    for key, severity, status in [
        (TOPIC, "medium", "open"),
        (OTHER, "critical", "recurred"),
        ("kafka.idempotency", "high", "open"),
        ("beh.tradeoff", "critical", "resolved"),
    ]:
        db_session.add(
            MemoryIssue(
                issue_key=str(uuid4()),
                user_id=api_user.id,
                topic_key=key,
                issue_type="knowledge_gap",
                title="待复习",
                severity=severity,
                status=status,
                evidence_ids=[],
            )
        )
    await db_session.commit()
    home = await _home(client)
    assert [item["severity"] for item in home["issues"]] == ["critical", "high", "medium"]
    assert home["recommended_topic"]["topic_key"] == OTHER


async def test_recent_misses_limit_applies_after_user_job_and_topic_scope(db_session, api_user):

    job = JobDescription(
        user_id=api_user.id,
        company="测试",
        title="工程师",
        role_category="backend",
        raw_text="存储",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    app = Application(user_id=api_user.id, job_id=job.id, stage="interview_1")
    db_session.add(app)
    await db_session.flush()
    row = await _session(db_session, api_user, days=3, application_id=app.id)
    db_session.add_all(
        [
            _turn(row, topic=OTHER, score=12),
            _turn(row, index=2, score=40, retry_score=61, retry_answer_text="我会先比较快照"),
            _turn(await _session(db_session, api_user), score=80),
            _turn(await _session(db_session, api_user, days=181), topic="kafka.idempotency"),
        ]
    )
    await db_session.commit()
    result = await recent_misses(
        db_session, user_id=api_user.id, application_id=app.id, relevant={TOPIC}, limit=1
    )
    assert [(item.topic_key, item.score) for item in result] == [(TOPIC, 61)]
    all_misses = await recent_misses(db_session, user_id=api_user.id)
    assert [item.topic_key for item in all_misses] == [OTHER]
