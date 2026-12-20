import json
from html import escape
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.providers.llm import MockLLMProvider
from app.services.interview_engine.evaluation import TurnEvalLLMResult
from scripts.interview_bench.grading import Observation, grade, review
from scripts.interview_bench.metrics import summarize
from scripts.interview_bench.replay import read_report
from scripts.interview_bench.report import render
from scripts.interview_bench.suite import fingerprint, load_suite

REVERSED = (
    "补充两种方案的新增支付人数计算：提升提交订单转化率新增400人，"
    "提升支付转化率新增300人，因此优先改提交订单环节。"
)


@pytest.fixture
def product():
    return next(g for g in load_suite(("transfer",)) if g.id == "product")


@pytest.mark.parametrize(
    ("advice", "problem"),
    [
        ("提高提交率新增 400 人支付。", "新增支付人数"),
        ("支付转化率提高５个百分点可新增３００人。", "新增支付人数"),
        ("提升提交率新增支付人数为500人。", "新增支付人数"),
        ("因此优先优化第一步。", "优先"),
        ("优先提升提交转化率。", "优先"),
        ("建议优先改提交订单这一步。", "优先"),
        ("再分别按入口人数和提交人数乘以5个百分点，比较新增支付人数。", "新增提交人数"),
        ("按入口人数×前一步转化率×5个百分点核算新增支付人数。", "新增提交人数"),
    ],
)
def test_review_flags_direct_numeric_claim_or_wrong_priority(product, advice, problem):
    obs = Observation(score=0, improvements=[advice])
    review(obs, product.cases[0], product)
    assert len(obs.issues) == 1
    assert problem in obs.issues[0] and "待复核" in obs.issues[0]


@pytest.mark.parametrize(
    "advice",
    [
        "提升支付率新增400人，提高提交率新增300人，优先改提交到支付这一步。",
        "提高提交率会多500人提交，按60%支付率多300人支付，优先改善提交订单到支付。",
        "补算提高提交转化率方案：10000×5%×60%=300人，并据此比较400人与300人。",
        "补充两种方案的新增支付人数计算，并据此说明优先改哪一步。",
        "不应优先改提交订单环节。提交率新增400人是错误的。",
        "若支付率只能提高3个百分点，则优先改提交订单环节。",
        "当支付率只能提高3个百分点时，优先改提交环节。",
        "优先改提交订单环节，还是优先提升支付率？",
        "提高提交率新增400人？请核对乘法。",
        "优先改提交后支付转化率，提交率新增4000人次的说法需要核实。",
        "入口人数和提交人数乘5个百分点，前者再乘支付率，比较新增支付人数。",
        "入口人数乘5个百分点得到新增提交数，再按支付率折算为新增支付数。",
        "不要按入口人数和提交人数乘以5个百分点，比较新增支付人数。",
    ],
)
def test_review_ignores_correct_conditional_and_ambiguous_feedback(product, advice):
    obs = Observation(score=0, improvements=[advice])
    review(obs, product.cases[0], product)
    assert not obs.issues


def test_review_requires_the_same_product_funnel(product):
    for change in ({"id": "other"}, {"question": product.question.replace("8000", "7000")}):
        obs = Observation(score=0, improvements=[REVERSED])
        review(obs, product.cases[0], product.model_copy(update=change))
        assert not obs.issues


async def test_only_final_hint_is_checked_and_cannot_replace_improvements(product, monkeypatch):
    followup = TurnEvalLLMResult(
        score=45,
        needs_followup=True,
        followup_question="两种方案分别新增多少支付用户？",
        evidence=[],
        improvements=[],
        review_hint="优先改提交订单环节。",
    )
    hint = "提高支付率新增300人。"
    final = followup.model_copy(
        update=dict(needs_followup=False, followup_question=None, review_hint=hint)
    )
    evaluator = AsyncMock(side_effect=[followup, final])
    monkeypatch.setattr("scripts.interview_bench.grading.evaluate_answer_with_llm", evaluator)
    obs = await grade(MockLLMProvider(), product, product.cases[2])
    assert obs.review_hint == hint and not obs.error
    assert len(obs.issues) == 2 and "低分缺少模型改进建议" in obs.issues
    assert any("新增支付人数" in issue for issue in obs.issues)
    assert evaluator.await_count == 2 and "300人" not in str(evaluator.await_args_list)


def test_replay_rechecks_old_rows_and_preserves_escaped_hints(tmp_path):
    groups = load_suite(("transfer",))
    rows = [
        Observation(score=case.min_score, improvements=["补充计算。"]).row(group, case, 1)
        for group in groups
        for case in group.cases
    ]
    for row in rows:
        row.pop("review_hint", None)
    fragment = next(r for r in rows if r["key"] == "product/fragment")
    fragment.update(followups=["应优先改哪一步？"], replies=["不知道。"], improvements=[REVERSED])
    old = dict(
        version=1,
        suite_hash=fingerprint(groups),
        mode="voice",
        revision="old",
        created_at="now",
        model="mock",
        repeat=1,
        # At the minimum scores, refusal and wrong tie at zero in both groups.
        summary=summarize(rows, 8, 10, 0),
        rows=rows,
    )
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(old))
    checked = read_report(path)
    observed = next(r for r in checked["rows"] if r["key"] == fragment["key"])
    assert observed["score"] == fragment["score"] and observed["review_hint"] is None
    assert len(observed["issues"]) == 2
    assert all("待复核" in issue for issue in observed["issues"])

    hint = "<script>unsafe()</script>。优先改提交订单环节。"
    observed.update(improvements=["比较两种方案。"], review_hint=hint)
    path.write_text(json.dumps(checked))
    replay = read_report(path)
    row = next(r for r in replay["rows"] if r["key"] == fragment["key"])
    assert row["review_hint"] == hint and len(row["issues"]) == 1
    page = render(replay, old)
    assert escape(hint) in page and "<script>" not in page

    observed["review_hint"] = 42
    path.write_text(json.dumps(checked))
    with pytest.raises(ValidationError):
        read_report(path)
