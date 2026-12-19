"""Practice reports built from unsaved sessions, without a database or model."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSession, InterviewTurn
from app.services.interview_engine.practice_report import build_practice_report


def _turn(index, topic, score, *, skipped=False, answer="我先核对订单流水。"):
    return InterviewTurn(
        turn_index=index,
        topic_key=topic,
        question_text="如何验证结果？",
        answer_text=answer,
        score=score,
        evaluation_json={"skipped": skipped},
    )


async def _report(*turns, old=None):
    session = InterviewSession(
        session_kind="mock_interview",
        total_score=round(sum(t.score for t in turns) / max(1, len(turns))),
        report_json=old,
    )
    async with AsyncSession() as db:
        report = await build_practice_report(db, session, list(turns))
    assert report.verdict_label == report.summary
    assert len(report.summary) <= 90
    assert "入库" not in report.summary
    return report


@pytest.mark.parametrize(("score", "passes"), [(0, False), (64, False), (65, True), (74, True)])
async def test_lowest_complete_answer_gets_score_specific_advice(score, passes):
    report = await _report(
        _turn(1, "beh.conflict", 0, skipped=True),  # Partial reply before a skipped follow-up.
        _turn(2, "mysql.index", 74),
        _turn(3, "redis.persistence", score),
    )
    assert report.answered_count == 2
    assert [t.turn_index for t in report.weak_topics] == ([2, 3] if score == 74 else [3, 2])
    assert report.topic_radar[2].passed is passes
    assert (
        "第 2 题「MySQL 索引与回表」" if score == 74 else "第 3 题「Redis 持久化」"
    ) in report.summary
    assert f"{score} 分" in report.summary
    assert "65 分达标" in report.summary and "低于 75 分建议复习" in report.summary
    assert ("已达标" if passes else "未达标") in report.summary
    assert ("举例" if passes else "参考思路") in report.summary
    assert "跳过的 1 题" in report.summary


async def test_success_suggests_a_new_scenario_without_flagging_the_75_point_turn():
    report = await _report(_turn(1, "mysql.index", 90), _turn(2, "redis.persistence", 75))
    assert not report.weak_topics
    assert "均达到 75 分" in report.summary
    assert "换个场景" in report.summary and "第 2 题「Redis 持久化」" in report.summary


async def test_high_score_with_skips_points_to_unfinished_topic_without_calling_it_weak():
    report = await _report(
        _turn(1, "redis.persistence", 96),
        _turn(2, "mysql.index", 0, skipped=True, answer=None),
    )
    assert report.overall_score == 48 and report.answered_count == 1
    assert not report.weak_topics
    assert "按 0 分计入总分" in report.summary
    assert "补练「MySQL 索引与回表」" in report.summary


async def test_no_complete_answer_does_not_claim_a_weakness():
    report = await _report(
        _turn(1, "redis.persistence", 0, skipped=True),
        _turn(2, "mysql.index", 0, skipped=True, answer=None),
    )
    assert not report.weak_topics and report.answered_count == 0
    assert "跳过了全部 2 题" in report.summary
    assert "先练「Redis 持久化」" in report.summary
    assert "未达标" not in report.summary
    assert "没有题目" in (await _report()).summary


async def test_legacy_summary_and_topic_list_remain_intact():
    stored = {"summary": "保留旧版复盘建议。"}
    report = await _report(_turn(0, "redis.persistence", 0, skipped=True), old=stored)
    assert report.summary == stored["summary"]
    assert [topic.turn_index for topic in report.weak_topics] == [1]
