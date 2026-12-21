import json

import pytest
from pydantic import ValidationError

from app.providers.llm import MockLLMProvider
from scripts.interview_bench.grading import Observation, grade, review, targets_gap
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
    assert fingerprint(load_suite(("transfer",))).startswith("542461d8e43e")
    assert fingerprint(load_suite(("dialogue",))).startswith("d2efdb716ee1")
    assert fingerprint(load_suite(("dialogue_holdout",))).startswith("8b443b34486c")
    assert fingerprint(load_suite(("validation",))).startswith("152b20e6d89b")
    assert fingerprint(load_suite(("fieldwork",))).startswith("81185b31d675")
    assert fingerprint(load_suite(("confirmation",))).startswith("f194e2915181")


def test_submission_method_can_be_identified_by_quoting_the_original_clause():
    group = load_suite(("confirmation",))[0]
    case = next(c for c in group.cases if c.id == "two_turns")
    prompt = "校样上“纸稿可送到编辑部”这一项，按定稿应改成什么？"
    assert targets_gap(prompt, case, 0)
    assert targets_gap("“纸质稿件送到编辑部”这句话怎么修改？", case, 0)
    assert not targets_gap("纸稿上的字数改成多少字？", case, 0)
    assert not targets_gap("纸稿可送到编辑部吗？标题应改成什么？", case, 0)
    assert not targets_gap("纸稿可送到编辑部，截稿日期应改成什么？", case, 0)
    assert not targets_gap(prompt, next(c for c in group.cases if c.id == "decline"), 0)
    obs = Observation(
        score=70, improvements=["核对接收渠道"], followups=[prompt], replies=["我不知道。"]
    )
    review(obs, case, group)
    assert "第 1 次追问命中缺口，但未使用预设补答，待复核" in obs.issues
    assert obs.replies == ["我不知道。"] and obs.score == 70


@pytest.mark.parametrize(
    "group_id,prompt",
    [
        ("window_display", "同事面对背面，从他左手边起前两件分别是什么？"),
        ("board_walk", "冬冬从18号格掷出5点，最后停在哪一格？"),
    ],
)
def test_high_score_and_valid_quote_cannot_hide_skipped_corrections(group_id, prompt):
    group = next(g for g in load_suite(("fieldwork", "confirmation")) if g.id == group_id)
    case = next(c for c in group.cases if c.id == "two_turns")
    obs = Observation(
        score=90,
        strengths=["给出了第一步"],
        quotes=[case.answer[:12]],
        followups=[prompt],
        replies=[case.reply],
    )
    review(obs, case, group)
    assert obs.issues == ["追问次数不符"]


def test_title_conflicts_match_references_to_prior_records_but_not_concurrency():
    ticket = load_suite(("dialogue",))[0]
    for case in ticket.cases[1:4]:
        assert targets_gap("标题与已有记录不同时，你会返回什么结果？", case, 0)
        assert targets_gap("若冲突时读到原工单标题与本次不同，你会怎么处理？", case, 0)
        assert targets_gap("本次标题与已建工单不一致时怎么办？", case, 0)
        assert not targets_gap("原工单标题与本次相同，你会怎么处理？", case, 0)
        assert not targets_gap("你用什么机制防止并发写入？", case, 0)
    assert targets_gap("多个实例同时首次收到同号请求怎么办？", ticket.cases[-1], 0)
    assert not targets_gap("多个实例首次收到请求如何校验？", ticket.cases[-1], 0)


def test_full_width_times_match_only_the_current_gap():
    case = load_suite(("dialogue_holdout",))[1].cases[-1]
    assert targets_gap("１０：０７这次检查说明什么？", case, 1)
    assert not targets_gap("１０：０７这次检查说明什么？", case, 0)
    assert not targets_gap("１０：０４这次检查说明什么？", case, 1)


@pytest.mark.parametrize(
    "question",
    [
        "拒绝后只靠上传前检查，能确认桶里没留下文件吗？",
        "上传被拒后你如何确认该键下仍没有文件？",
        "上传前查过键后，上传被拒时你如何确认存储桶里确实没有留下该文件？",
        "上传被拒后，你如何确认存储桶里确实没有该文件？",
        "怎样核实这个键下依旧查不到对应对象？",
    ],
)
async def test_equivalent_storage_checks_release_the_second_reply(question):
    group = load_suite(("dialogue_holdout",))[0]
    case = group.cases[-1]
    final = json.loads(_response())
    final["evidence"] = [dict(quote="断言对应对象依旧不存在", comment="核实拒绝后的状态")]
    model = MockLLMProvider(
        [_response("怎么核实存储桶的状态？"), _response(question), json.dumps(final)]
    )
    obs = await grade(model, group, case)
    assert obs.replies == [case.reply, case.second_reply]
    assert case.second_reply in model.requests[-1][-1]["content"]
    assert not obs.issues


@pytest.mark.parametrize(
    "question",
    [
        "上传被拒后页面提示是什么？",
        "拒绝后页面提示是什么？",
        "上传前你如何确认该键下仍没有文件？",
        "上传之前如何确认桶里没有文件，拒绝后页面如何提示？",
        "上传被拒后如何确认该键的格式正确？",
        "拒绝后如何确认该键的格式正确？",
        "上传被拒后页面没有文件过大的提示怎么办？",
        "上传被拒后如何确认页面里仍没有该文件？",
        "上传被拒后本地缓存中找不到这个文件吗？",
        "上传前如何确认该键下没有文件？",
        "拒绝后，上传前桶里是否已有文件？",
        "拒绝后只做上传前检查，能确认页面提示吗？",
        "上传前桶里没有该文件，上传被拒后页面有什么变化？",
    ],
)
def test_rejection_or_initial_state_alone_does_not_release_the_second_reply(question):
    case = load_suite(("dialogue_holdout",))[0].cases[-1]
    assert not targets_gap(question, case, 1)


@pytest.mark.parametrize("missed", [0, 1])
def test_recheck_keeps_a_missed_scripted_reply_visible_even_with_a_passing_score(missed):
    group = load_suite(("dialogue_holdout",))[0]
    case = group.cases[-1]
    obs = Observation(
        score=90,
        strengths=["列出相邻的输入"],
        quotes=["2097151 字节比上限小一字节"],
        followups=["你会怎么核实存储桶的状态？", "上传被拒后你如何确认该键下仍没有文件？"],
        replies=[case.reply, case.second_reply],
        issues=["旧版关键词未命中"],
    )
    obs.replies[missed] = "我不知道。"
    review(obs, case, group)
    assert obs.issues == [f"第 {missed + 1} 次追问命中缺口，但未使用预设补答，待复核"]
    assert obs.replies[missed] == "我不知道。" and obs.score == 90


def test_recheck_accepts_the_planned_refusal():
    group = load_suite(("dialogue",))[0]
    case = next(c for c in group.cases if c.id == "decline")
    obs = Observation(
        score=70,
        improvements=["说明标题冲突时的处理"],
        followups=["若冲突时读到原工单标题与本次不同，你会怎么处理？"],
        replies=[case.reply],
    )
    review(obs, case, group)
    assert not obs.issues


@pytest.mark.parametrize(
    ("name", "count"),
    [
        ("dialogue", 10),
        ("dialogue_holdout", 8),
        ("validation", 8),
        ("fieldwork", 12),
        ("confirmation", 10),
    ],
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
