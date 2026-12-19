"""Offline grading should prefer explanations over repeated signal words."""

import pytest

from app.services.interview_engine.sessions import score_answer

RUBRIC = [
    {"point": "AOF", "detail": "追加写命令日志，重放操作", "weight": 50},
    {"point": "RDB", "detail": "保存快照，恢复速度快", "weight": 50},
]
CORRECT = "AOF 追加写命令日志，重启后重放操作。RDB 保存快照，恢复速度快。"


@pytest.mark.parametrize(
    "answer",
    [
        "线上指标，因为所以方案结果，比如例如 QPS ms。" * 16,
        "线上我们做了优化，因为方案中有指标，所以结果非常好。" * 12,
        "AOF RDB 例如结果指标。" * 24,
        "AOF 不会追加写命令日志。RDB 不会保存快照。",
        "我不知道 AOF 和 RDB 的区别。因为线上方案结果指标比如例如 QPS ms。",
    ],
)
def test_keywords_and_padding_cannot_clear_an_incorrect_answer(answer):
    for rubric in (None, RUBRIC):
        score, _ = score_answer(answer, rubric=rubric)
        assert score < 75


def test_concise_answer_can_pass_and_swapped_definitions_cannot():
    swapped = "RDB 追加写命令日志，重启后重放操作。AOF 保存快照，恢复速度快。"
    good, result = score_answer(CORRECT, rubric=RUBRIC)
    wrong, _ = score_answer(swapped, rubric=RUBRIC)
    assert wrong < 75 <= good
    assert result["evidence_quote"] == CORRECT
    assert score_answer(CORRECT, rubric=RUBRIC) == (good, result)


@pytest.mark.parametrize(
    "answer",
    [
        "RDB 是追加写命令日志，重启后重放操作，AOF 保存快照，恢复速度快。",
        "RDB 追加写命令日志而 AOF 保存快照。",
        "RDB 追加写命令日志 AOF 保存快照。",
        "保存快照的是 AOF，追加写命令日志的是 RDB。",
        "AOF 不会追加写命令日志，也不会重放操作。RDB 并非保存快照，恢复速度也不快。",
        "AOF 不是通过追加写命令日志实现的，RDB 没有通过保存快照实现。",
        "AOF 是保存快照而非追加写命令日志，RDB 是重放操作而非保存快照。",
    ],
)
def test_swapped_or_negated_explanations_earn_no_rubric_credit(answer):
    score, result = score_answer(answer, rubric=RUBRIC)
    assert score < 65
    assert result["strengths"] == []


@pytest.mark.parametrize(
    "answer",
    [
        "AOF 追加写命令日志，重启后重放操作，RDB 保存快照，恢复时加载快照就能恢复，速度快。",
        "AOF 追加写命令日志而 RDB 保存快照。",
        "保存快照的是 RDB，追加写命令日志的是 AOF。",
        "AOF 不是保存快照而是追加写命令日志，RDB 并非重放操作，而是保存快照。",
        "AOF 不仅追加写命令日志，还能重放操作。RDB 保存快照。",
    ],
)
def test_positive_explanations_stay_with_their_own_concept(answer):
    score, _ = score_answer(answer, rubric=RUBRIC)
    assert score >= 75


def test_chinese_labels_get_credit_only_for_their_own_explanations():
    rubric = [
        {"point": "栈", "detail": "后进先出", "weight": 40},
        {"point": "队列", "detail": "先进先出", "weight": 60},
    ]
    good, _ = score_answer("栈后进先出，队列先进先出。", rubric=rubric)
    partial, result = score_answer("栈后进先出，队列也是后进先出。", rubric=rubric)
    wrong, _ = score_answer("栈先进先出，队列后进先出。", rubric=rubric)
    assert wrong < partial < 65 <= good
    assert result["strengths"] == ["回答涉及采分点：栈。"]


def test_identifier_inside_another_word_is_not_a_named_concept():
    rubric = [{"point": "SQL", "detail": "结构化查询", "weight": 100}]
    wrong, _ = score_answer("NoSQL使用结构化查询。", rubric=rubric)
    good, _ = score_answer("SQL是结构化查询语言。", rubric=rubric)
    assert wrong < 65 <= good


def test_repeating_a_followup_does_not_increase_its_weight():
    first = "我会用 AOF 追加写命令日志，因为故障后需要重放操作。"
    once, _ = score_answer(first, rubric=RUBRIC)
    repeated, _ = score_answer("\n".join([first] * 3), rubric=RUBRIC)
    assert repeated == once < 75


def test_structured_explanation_outranks_keyword_list_without_rubric():
    good = (
        "线上订单服务偶发重复写入。我先核对日志，发现重试任务同时执行。"
        "因为消息可能被重复投递，所以我给订单号添加唯一约束。"
        "我用两次并发请求验证结果，重复写入从 5% 降至 0%。"
    )
    weak = "线上 方案 结果 因为 所以 指标 QPS ms " * 15
    assert score_answer(good)[0] > score_answer(weak)[0]
