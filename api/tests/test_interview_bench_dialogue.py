import json

import pytest
from pydantic import ValidationError

from app.providers.llm import MockLLMProvider
from scripts.interview_bench.grading import grade, targets_gap
from scripts.interview_bench.suite import Case, fingerprint, load_suite


def _two_steps():
    return dict(
        id="missing",
        answer="先提出假设。",
        min_score=80,
        max_score=100,
        reason="两次补全。",
        followup=True,
        targets=["验证"],
        reply="核对数据。",
        second_targets=["指标"],
        second_reply="对比尾延迟和吞吐量。",
    )


def _response(question=None):
    return json.dumps(
        dict(
            score="仅分析" if question else "完整",
            needs_followup=bool(question),
            followup_question=question,
            improvements=[],
            evidence=[] if question else [dict(quote="对比尾延迟和吞吐量", comment="选定监控项")],
        )
    )


def test_original_recording_ids_stay_stable():
    assert fingerprint(load_suite()).startswith("f9c871cc6791")
    assert fingerprint(load_suite(("backend", "controls"))).startswith("589a6e4097b8")


def test_title_conflicts_match_references_to_prior_records_but_not_concurrency():
    ticket = load_suite(("dialogue",))[0]
    for case in ticket.cases[1:4]:
        assert targets_gap("标题与已有记录不同时，你会返回什么结果？", case, 0)
        assert not targets_gap("你用什么机制防止并发写入？", case, 0)


@pytest.mark.parametrize(
    ("name", "count"), [("dialogue", 10), ("dialogue_holdout", 8), ("validation", 8)]
)
def test_dialogue_suites_include_both_direct_and_multi_turn_examples(name, count):
    cases = [c for g in load_suite((name,)) for c in g.cases]
    assert len(cases) == count
    assert {c.expected_turns for c in cases} == {0, 1, 2}


@pytest.mark.parametrize("missing", ["reply", "second_reply", "second_targets"])
def test_reject_incomplete_dialogue(missing):
    data = _two_steps()
    del data[missing]
    with pytest.raises(ValidationError):
        Case.model_validate(data)


@pytest.mark.parametrize("matched", [True, False])
async def test_script_releases_only_the_reply_to_the_current_gap(matched):
    group = load_suite(("controls",))[0]
    case = Case.model_validate(_two_steps())
    question = "你对比哪些指标？" if matched else "要上线吗？"
    model = MockLLMProvider([_response("如何验证？"), _response(question), _response()])
    obs = await grade(model, group, case)
    assert len(model.requests) == 3
    payloads = [request[-1]["content"] for request in model.requests]
    assert case.reply not in payloads[0] and case.reply in payloads[1]
    assert case.second_reply not in payloads[1]
    assert (case.second_reply in payloads[2]) is matched
    assert obs.row(group, case, 1)["expect_followup"] == 2
    if matched:
        assert not obs.issues and obs.replies == [case.reply, case.second_reply]
    else:
        assert any("第 2 次" in issue for issue in obs.issues)
        assert obs.replies[-1] == "我不知道。"


async def test_premature_final_score_cannot_pass_a_two_exchange_case():
    case = Case.model_validate(_two_steps())
    model = MockLLMProvider([_response("怎样验证？"), _response()])
    obs = await grade(model, load_suite(("controls",))[0], case)
    assert "追问次数不符" in obs.issues
    assert "高分缺少有效引文" in obs.issues
