from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.services.memory_engine.inferencer import InferenceObservation, infer_all
from app.services.memory_engine.projector import ProjectionObservation, _story_issues

OWNER = uuid4()
TOPIC = "beh.project_ownership"
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def clarity(index, score):
    return ProjectionObservation(
        id=f"reply-{index}",
        source_id="record",
        ref_id="session",
        topic_key=TOPIC,
        source_type="mock_interview",
        observation_type="experience_clarity",
        score_normalized=score,
        quote=f"我参与了项目的第{index}阶段",
        source_order=100 + index,
    )


@pytest.mark.parametrize(
    ("scores", "ids"),
    [
        ([0.4, 0.9, 0.5], []),
        ([0.4, 0.5, 0.9], []),
        ([0.4, 0.6], []),
        ([0.4, None, 0.5], []),
        ([0.4, 0.9, 0.4, 0.5], ["reply-3", "reply-4"]),
        ([0.4, 0.5, 0.3], ["reply-2", "reply-3"]),
    ],
)
def test_only_latest_adjacent_followups_can_trigger(scores, ids):
    rows = [clarity(i, s) for i, s in enumerate(scores, 1)]
    for data in (rows, list(reversed(rows))):
        issues = list(_story_issues(OWNER, data))
        assert [key for issue in issues for key in issue.evidence_ids] == ids


def test_do_not_merge_different_contexts_or_repeat_quotes():
    first, second = clarity(1, 0.3), clarity(2, 0.4)
    for fields in [
        {"source_order": 103},
        {"source_order": 202},
        {"source_id": "other"},
        {"source_order": None},
        {"ref_id": "other"},
        {"quote": first.quote},
        {"id": first.id},
        {"source_order": 101},
    ]:
        assert not list(_story_issues(OWNER, [first, replace(second, **fields)]))


def test_clarity_is_feedback_not_a_second_ability_score():
    result = InferenceObservation(
        id="a",
        topic_key=TOPIC,
        observed_at=NOW,
        source_type="real_interview",
        reliability=1,
        score_normalized=0.85,
        difficulty_level=2,
    )
    explanation = replace(
        result, id="b", observation_type="experience_clarity", score_normalized=0.2
    )
    assert infer_all([result], as_of=NOW) == infer_all([result, explanation], as_of=NOW)
