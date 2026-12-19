"""Exercise the session response without a database or a model provider."""

import json
from copy import deepcopy

import pytest

from app.models import InterviewSession, InterviewTurn
from app.services.interview_engine.public_blueprint import public_blueprint
from app.services.interview_engine.sessions import serialize_session


@pytest.mark.parametrize("kind", ["mock", "mock_interview"])
def test_active_session_keeps_grading_material_server_side(kind):
    slot = {
        "order": 1,
        "topic_key": "redis.persistence",
        "topic_label": "Redis 持久化",
        "domain_group": "缓存",
        "quota_type": "foundation",
        "difficulty_level": 2,
        "selection_reason": "本场指定考点",
        "is_focus": True,
    }
    public = {
        "mode": "voice",
        "role_category": "backend",
        "role_source": "explicit",
        "total_questions": 1,
        "strategy": {"mode": "explore", "days_until": 21, "target_weight": 1.4, "exploration": 1},
        "quotas": {"foundation": 1},
        "coverage": {
            "by_quota": {"foundation": 1},
            "distinct_topics": 1,
            "bank_questions": 1,
            "focus_topic_keys": ["redis.persistence"],
            "focus_share": 1.0,
        },
        "slots": [slot],
    }
    stored = deepcopy(public)
    stored["slots"][0].update(
        bank_question_id="internal",
        question_text="怎样恢复数据？",
        reference_outline="internal",
        rubric=[{"point": "internal", "weight": 100}],
        followup_hints=["internal"],
        common_pitfalls=["internal"],
        resume_excerpt="internal",
        jd_excerpt="internal",
        experience_id="internal",
        previous_weakness="internal",
        new_internal_field={"private": "internal"},
    )
    session = InterviewSession(session_kind=kind, status="active", blueprint_json=stored)
    turn = InterviewTurn(
        turn_index=1,
        question_text="怎样恢复数据？",
        followups_json=[{"question": "能说说恢复的步骤吗？", "answer": ""}],
    )
    before = deepcopy(stored)
    response = serialize_session(session, [turn])
    assert response["session"]["blueprint"] == public
    assert "internal" not in json.dumps(response, ensure_ascii=False)
    assert response["turns"][0]["question_text"] == turn.question_text
    assert response["turns"][0]["followups"] == turn.followups_json
    response["session"]["blueprint"]["coverage"]["focus_topic_keys"].clear()
    assert session.blueprint_json == before


def test_unrecognized_nested_data_stays_private_and_slot_positions_are_stable():
    private = {"reference_outline": "internal"}
    assert public_blueprint(
        {
            "new_field": private,
            "role_note": private,
            "strategy": {"mode": "sprint", "new_field": private},
            "coverage": {
                "by_quota": {"resume": 1, "new_field": private},
                "focus_topic_keys": ["redis.persistence", private],
                "new_field": private,
            },
            "quotas": {"resume": 1, "jd": private, "new_field": 1},
            "slots": [None, {"order": 2, "topic_label": private}],
        }
    ) == {
        "strategy": {"mode": "sprint"},
        "coverage": {"by_quota": {"resume": 1}, "focus_topic_keys": ["redis.persistence"]},
        "quotas": {"resume": 1},
        "slots": [{}, {"order": 2}],
    }
    assert public_blueprint(None) is None


@pytest.mark.parametrize(
    ("kind", "status"),
    [("mock_interview", "completed"), ("real_audio_review", "active")],
)
def test_historical_and_audio_sessions_keep_their_existing_payload(kind, status):
    plan = {"slots": [{"reference_outline": "历史思路"}], "audio_meta": {"duration": 20}}
    report = {"summary": "历史报告"}
    session = InterviewSession(
        session_kind=kind, status=status, blueprint_json=deepcopy(plan), report_json=report.copy()
    )
    data = serialize_session(session, [])["session"]
    assert data["blueprint"] == plan
    assert data["report"] == report
