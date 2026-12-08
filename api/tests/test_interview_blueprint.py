from __future__ import annotations

import math

import pytest

from app.services.interview_engine.blueprint import (
    allocate_quotas,
    clamp_difficulty,
    compute_strategy,
    generate_questions,
    plan_blueprint,
)


def _candidate(
    key: str,
    bucket: str,
    *,
    experience_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "topic_key": key,
        "topic_label": key.replace(".", " ").title(),
        "domain_group": "engineering",
        "quota_type": bucket,
        "experience_id": experience_id,
        "resume_excerpt": "",
        "jd_excerpt": "",
        "previous_weakness": "",
    }


def test_strategy_formula_by_days_until_interview() -> None:
    assert compute_strategy(None) == {
        "days_until": 21,
        "target_weight": 1.446,
        "exploration": 1.0,
        "mode": "explore",
    }
    assert compute_strategy(7)["exploration"] == 0.5
    sprint = compute_strategy(2)
    assert sprint["exploration"] == 0.0
    assert sprint["mode"] == "sprint"
    assert sprint["target_weight"] > 2.6
    assert math.isclose(sprint["target_weight"], 1 + 2 * math.exp(-2 / 14), abs_tol=0.001)


def test_largest_remainder_quota_allocation() -> None:
    for total in (6, 8, 5):
        quotas = allocate_quotas(total)
        assert sum(quotas.values()) == total
        assert set(quotas) == {"memory", "jd", "foundation", "resume", "behavior"}
    assert allocate_quotas(6) == {
        "memory": 2,
        "jd": 1,
        "foundation": 1,
        "resume": 1,
        "behavior": 1,
    }


def test_fallback_chain_for_brand_new_user() -> None:
    plan = plan_blueprint(
        candidates={
            "memory": [],
            "jd": [],
            "foundation": [
                _candidate("mysql.index", "foundation"),
                _candidate("redis.persistence", "foundation"),
                _candidate("kafka.idempotency", "foundation"),
            ],
            "resume": [_candidate("beh.project_ownership", "resume", experience_id="exp-1")],
            "behavior": [
                _candidate("beh.tradeoff", "behavior"),
                _candidate("beh.troubleshoot", "behavior"),
            ],
        },
        total_questions=6,
        employment_type="campus",
    )
    assert len(plan.slots) == 6
    assert [slot.order for slot in plan.slots] == list(range(1, 7))
    assert all(slot.quota_type in {"jd", "foundation", "resume", "behavior"} for slot in plan.slots)
    assert {slot.topic_key for slot in plan.slots}


def test_resume_experience_cap_max_two() -> None:
    plan = plan_blueprint(
        candidates={
            "memory": [],
            "jd": [],
            "foundation": [_candidate("mysql.index", "foundation")],
            "resume": [
                _candidate("beh.project_ownership", "resume", experience_id="exp-1"),
                _candidate("beh.tradeoff", "resume", experience_id="exp-1"),
                _candidate("beh.troubleshoot", "resume", experience_id="exp-1"),
                _candidate("beh.conflict", "resume", experience_id="exp-2"),
                _candidate("beh.motivation", "resume", experience_id="exp-2"),
                _candidate("arch.system_design", "resume", experience_id="exp-2"),
            ],
            "behavior": [_candidate("beh.motivation", "behavior")],
        },
        total_questions=8,
        employment_type="campus",
    )
    resume_slots = [slot for slot in plan.slots if slot.quota_type == "resume"]
    assert resume_slots
    assert max(
        sum(slot.experience_id == experience_id for slot in resume_slots)
        for experience_id in {slot.experience_id for slot in resume_slots}
    ) <= 2
    assert len(plan.slots) == 8


def test_difficulty_clamping_by_level() -> None:
    assert clamp_difficulty("intern", requested=3, quota_type="foundation") == 1
    assert clamp_difficulty("campus", requested=2, quota_type="memory") == 1
    assert clamp_difficulty("junior", requested=3, quota_type="jd") == 2
    assert clamp_difficulty("senior", requested=1, quota_type="foundation") == 3


@pytest.mark.asyncio
async def test_llm_question_generation_failure_uses_fallback_bank() -> None:
    class FailingProvider:
        async def complete_structured(self, *args, **kwargs):
            raise TimeoutError("model timeout")

    slots = [
        {
            "order": 1,
            "quota_type": "memory",
            "topic_key": "redis.persistence",
            "topic_label": "Redis 持久化",
            "difficulty_level": 2,
            "resume_excerpt": "",
            "jd_excerpt": "",
            "previous_weakness": "",
        }
    ]
    questions = await generate_questions(slots, provider=FailingProvider())
    assert len(questions) == 1
    assert questions[0].topic_key == "redis.persistence"
    assert 20 <= len(questions[0].question_text) <= 160
