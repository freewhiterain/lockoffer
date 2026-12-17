import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.models import KnowledgeState, User
from app.services.memory_engine.gate import apply_evidence_gate
from app.services.memory_engine.inferencer import InferenceObservation, infer_all
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.review_queue import build_review_queue
from app.services.memory_engine.source import upsert_source

TOPIC = "redis.persistence"
START = datetime(2026, 1, 1, 12, tzinfo=UTC)
DAY = timedelta(days=1)


def _answer(day, score=1.0, **changes):
    fields = {
        "id": str(day),
        "topic_key": TOPIC,
        "observed_at": START + day * DAY,
        "source_type": "real_interview",
        "reliability": 1.0,
        "score_normalized": score,
        "difficulty_level": 3,
    }
    return InferenceObservation(**(fields | changes))


def _gate(answers, at):
    state = infer_all(answers, as_of=at)[TOPIC]
    return apply_evidence_gate(topic_key=TOPIC, state=state, observations=answers, as_of=at)


def test_intervals_grow_on_distinct_successful_days_then_reset_after_a_lapse():
    answers = []
    for day, interval in enumerate([1, 3, 7, 14, 30, 30]):
        answers.append(_answer(day))
        at = START + day * DAY
        assert _gate(answers, at).next_review_at == at + interval * DAY

    # The posterior can still be strong after one mistake. Don't wait a month to revisit it.
    answers.append(_answer(6, 0.74))
    gate = _gate(answers, START + 6 * DAY)
    assert gate.status == "mastered"
    assert gate.next_review_at == START + 7 * DAY
    answers.append(_answer(7, 0.75))
    assert _gate(answers, START + 7 * DAY).next_review_at == START + 8 * DAY


def test_same_day_repetitions_do_not_extend_the_interval_or_hide_a_weak_answer():
    answers = [_answer(day) for day in range(4)]
    retry_at = START + 3 * DAY + timedelta(hours=1)
    answers.append(_answer(3, id="retry", observed_at=retry_at))
    assert _gate(answers, retry_at).next_review_at == retry_at + 14 * DAY
    answers.append(_answer(3, 0.5, id="weak"))
    assert _gate(list(reversed(answers)), retry_at).next_review_at == retry_at + DAY


def test_only_scored_direct_answers_in_window_can_schedule_reviews():
    at = START + DAY
    invalid = [
        _answer(-180),
        _answer(1, None),
        _answer(1, reliability=0.0),
        _answer(1, weight_fraction=0.0),
        _answer(1, observation_type="experience_clarity"),
        _answer(1, source_type="jd_target"),
        _answer(1, source_type="library_doc"),
        _answer(1, source_type="web"),
        _answer(1, source_type="self_check"),
        _answer(1, source_type="resume_claim"),
        _answer(2),
    ]
    gate = _gate(invalid, at)
    assert gate.next_review_at is None
    assert gate.direct_weight == gate.distinct_days == 0

    answers = [_answer(0, 0.4, source_type="mock_interview", reliability=0.8), *invalid]
    gate = _gate(answers, at)
    assert gate.status == "unassessed"
    assert gate.direct_weight == 0.8 and gate.distinct_days == 1
    assert gate.next_review_at == at
    assert infer_all(answers, as_of=at)[TOPIC].last_assessed_at == START


def test_untrusted_material_and_future_answers_do_not_shift_the_posterior():
    original = [_answer(0, 0.1)]
    external = [_answer(1, source_type=kind) for kind in ("jd_target", "library_doc", "web")]
    before = infer_all(original, as_of=START + DAY)
    after = infer_all([*original, *external, _answer(2)], as_of=START + DAY)
    assert after == before


def test_one_day_of_strong_answers_does_not_start_maintenance():
    answers = [_answer(0, id=str(i)) for i in range(5)]
    gate = _gate(answers, START)
    assert gate.status == "mastered"
    assert gate.next_review_at is None


def test_one_day_of_strong_answers_cannot_hide_a_miss():
    last = START + timedelta(hours=2)
    answers = [
        _answer(0, id="first"),
        _answer(0, 0.74, id="miss", observed_at=START + timedelta(hours=1)),
        _answer(0, id="last", observed_at=last),
    ]
    gate = _gate(answers, last)
    assert gate.status == "proficient"
    assert gate.distinct_days == 1
    assert gate.next_review_at == last + DAY

    answers[1] = _answer(0, 0.75, id="pass", observed_at=START + timedelta(hours=1))
    assert _gate(answers, last).next_review_at is None


async def _source(db, user, day, *, ref_id=None, version=1, score=1.0):
    return await upsert_source(
        db,
        user_id=user.id,
        source_type="real_interview",
        ref_id=ref_id or uuid4(),
        version=version,
        occurred_at=START + DAY * day,
        content_text=json.dumps(
            {
                "topic_key": TOPIC,
                "score_normalized": score,
                "difficulty_level": 3,
                "quote": "我选用 AOF 来保证 Redis 的持久化。",
            },
            ensure_ascii=False,
        ),
    )


async def test_recompute_persists_maintenance_and_retracts_replaced_or_removed_answers(db_session):
    user = User(email=f"{uuid4()}@example.org", password_hash="test", name="间隔复习")
    db_session.add(user)
    await db_session.flush()
    original = await _source(db_session, user, 0)
    later = await _source(db_session, user, 1)
    await recompute_user_memory(db_session, user_id=user.id, as_of=START + DAY)

    state = await db_session.scalar(
        select(KnowledgeState).where(
            KnowledgeState.user_id == user.id, KnowledgeState.topic_key == TOPIC
        )
    )
    assert state.status == "proficient"
    assert state.next_review_at == START + 4 * DAY
    await recompute_user_memory(db_session, user_id=user.id, as_of=START + 2 * DAY)
    assert state.next_review_at == START + 4 * DAY

    queue = await build_review_queue(db_session, user_id=user.id, as_of=START + 4 * DAY, limit=5)
    assert queue["total"] == queue["due_count"] == 1
    (item,) = queue["items"]
    assert item["status"] == "proficient" and item["mastery_score"] == state.mastery_score
    assert item["practice"]["focus_topic_keys"] == [TOPIC]
    assert item["review_at"] == state.next_review_at

    replacement = await _source(db_session, user, 1, ref_id=later.ref_id, version=2, score=0.4)
    await recompute_user_memory(db_session, user_id=user.id, as_of=START + 2 * DAY)
    assert state.next_review_at == START + 2 * DAY
    assert state.direct_question_count_180d == 2

    for source in (replacement, original):
        await db_session.delete(source)
    await db_session.flush()
    await recompute_user_memory(db_session, user_id=user.id, as_of=START + 2 * DAY)
    queue = await build_review_queue(db_session, user_id=user.id, as_of=START + 2 * DAY, limit=5)
    assert queue == {"total": 0, "due_count": 0, "items": []}
