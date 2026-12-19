from datetime import UTC, datetime, timedelta

from app.models import InterviewSession, InterviewTurn, User
from app.services.interview_engine.practice_report import build_practice_report
from app.services.interview_engine.reporting import ABILITY_DIMENSIONS, compare_sessions


async def test_legacy_report_numbers_stay_aligned_without_rewriting_turns(db_session):
    session = InterviewSession(
        session_kind="mock",
        total_score=78,
        blueprint_json={"demo_transcript": True},
        report_json={"summary": "示例", "is_demo": True},
    )
    turns = [
        InterviewTurn(
            turn_index=index,
            topic_key=key,
            question_text="谈谈项目经历",
            answer_text="结合执行计划和线上日志确认。",
            score=score,
        )
        for index, key, score in [(0, "mysql.index", 88), (1, "redis.persistence", 52)]
    ]
    report = await build_practice_report(db_session, session, turns)
    assert report.is_demo
    assert [turn.turn_index for turn in report.turns] == [1, 2]
    assert [topic.turn_index for topic in report.topic_radar] == [1, 2]
    assert [topic.turn_index for topic in report.weak_topics] == [2]
    assert report.general_abilities.evidence_turns["专业深度"] == [1, 2]
    assert [turn.turn_index for turn in turns] == [0, 1]


async def test_only_prior_comparable_rounds_contribute_to_history(db_session):
    owner, other = [
        User(name=key, password_hash="unused", email=f"{key}@example.org")
        for key in ("practice", "other")
    ]
    db_session.add_all([owner, other])
    await db_session.flush()
    now = datetime.now(UTC).replace(hour=12)

    def add(
        offset,
        score,
        *,
        role="backend",
        mode="text",
        kind="mock_interview",
        round_type="tech_1",
        user=owner,
        demo=False,
        values=None,
    ):
        session = InterviewSession(
            user_id=user.id,
            session_kind=kind,
            interview_type=round_type,
            status="completed",
            total_score=score,
            completed_at=now + timedelta(minutes=offset),
            blueprint_json={"role_category": role, "mode": mode},
            report_json={
                "is_demo": demo,
                "general_abilities": {
                    "method": "topic_mean",
                    "dimensions": list(ABILITY_DIMENSIONS),
                    "current": values,
                },
            },
        )
        db_session.add(session)
        return session

    first = add(-15, 41, kind="mock", values=[None, None, 55, 41, None, None])
    second = add(-10, 0, values=[None, None, None, 0, None, None])
    add(-8, 72, user=other)
    add(-7, 72, role="frontend")
    add(-6, 73, round_type="hr")
    add(-5, 74, mode="voice")
    add(-4, 75, kind="real_audio_review")
    add(-3, 76, demo=True)
    estimate = add(-2, 20)
    estimate.report_json["has_provisional_grades"] = True
    current = add(0, 83)
    add(5, 85)
    await db_session.flush()

    result = await compare_sessions(db_session, current)
    assert result.prior_count == 2
    assert result.previous_score == 0
    assert [t.session_id for t in result.trend] == [first.id, second.id, current.id]
    assert [t.score for t in result.trend] == [41, 0, 83]
    assert result.historical_avg == [None, None, 55, 20, None, None]
    approx = InterviewTurn(
        turn_index=1,
        topic_key="mysql.index",
        question_text="如何查索引？",
        answer_text="通过执行计划查看。",
        score=63,
        evaluation_json={"provisional": True},
    )
    report = await build_practice_report(db_session, current, [approx])
    assert report.has_provisional_grades and not report.mastery_trend
    assert report.previous_score is None and report.comparable_sessions == 0
    assert report.general_abilities.evidence_turns["专业深度"] == []
    assert report.general_abilities.current == [None] * 6


async def test_evidence_is_limited_to_graded_answers_and_spoken_time(db_session):
    session = InterviewSession(session_kind="mock_interview", total_score=62)

    def turn(index, key, score, answer, **kwargs):
        return InterviewTurn(
            topic_key=key,
            score=score,
            turn_index=index,
            question_text="谈谈项目经历",
            answer_text=answer,
            evaluation_json={"evidence_quote": answer},
            **kwargs,
        )

    spoken = turn(1, "redis.persistence", 90, "这是语音。", audio_duration_sec=4)
    typed = turn(2, "beh.conflict", 96, "这段文字没有进入语速统计。")
    skipped = turn(3, "beh.tradeoff", 0, None)
    report = await build_practice_report(db_session, session, [spoken, typed, skipped])
    assert report.speech_stats.words_per_min == 60
    assert report.general_abilities.current == [None, None, None, 90, 96, None]
    assert report.general_abilities.evidence_turns["专业深度"] == [1]
    assert report.general_abilities.evidence_turns["协作影响"] == [2]
    assert report.turns[0].quote_verified
    assert not report.turns[2].quote_verified
    assert report.answered_count == 2


async def test_finish_matches_replay_and_text_has_no_speed(client):
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": "report@example.org", "name": "练习", "password": "LongPassword321"},
    )
    headers = {"Authorization": "Bearer " + res.json()["data"]["access_token"]}
    prior = None
    for _ in range(2):
        res = await client.post(
            "/api/v1/interviews/sessions",
            headers=headers,
            json={"total_questions": 1, "focus_topic_keys": ["redis.persistence"]},
        )
        data = res.json()["data"]
        path = "/api/v1/interviews/sessions/" + data["session"]["id"]
        turn_id = data["turns"][0]["id"]
        answer = (
            "我选择持久化方案时，会先确认业务可以容忍的数据丢失窗口，"
            "再比较快照和追加日志的成本，最后通过实际故障演练验证恢复耗时。"
        )
        response = await client.post(
            path + "/turns/" + turn_id + "/answer", headers=headers, json={"answer_text": answer}
        )
        assert "turn_complete" in response.text
        finished = await client.post(path + "/finish", headers=headers)
        assert finished.status_code == 200
        report = finished.json()["data"]["report"]
        replay = await client.get(path + "/report", headers=headers)
        assert replay.json()["data"]["report"] == report
        assert report["speech_stats"]["words_per_min"] is None
        assert report["speech_stats"]["duration_min"] is None
        assert report["speech_stats"]["unavailable_reason"]
        assert report["turns"][0]["quote"] in answer
        assert report["turns"][0]["quote_verified"]
        assert report["previous_score"] == prior
        assert report["comparable_sessions"] == int(prior is not None)
        assert report["general_abilities"]["historical_avg"][3] == prior
        assert report["general_abilities"]["historical_avg"][4] is None
        prior = report["overall_score"]
