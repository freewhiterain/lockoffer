from datetime import UTC, datetime

from app.models import Application, InterviewSession, InterviewTurn, JobDescription, Resume
from app.services.interview_engine.sprint import _required_topics
from app.services.interview_engine.sprint_evidence import extract_resume_metrics


def test_extract_whole_measurements_from_visible_claims_only():
    resume = Resume(
        content_json={
            "basics": {"phone": "13800000000", "headline": "随时到岗，预计 3 天"},
            "projects": [
                {
                    "id": "120人",
                    "name": "月湾",
                    "bullets": [
                        {"id": "7秒", "text": "AOF 演练 10,000 QPS，99.95% 的请求低于 12.5 ms。"},
                        {"text": "服务 2.5 万人，延迟下降 31%，延迟下降 31%。"},
                    ],
                }
            ],
            "internships": [{"bullets": [{"text": "恢复耗时 8 毫秒。"}]}],
            "skills": [{"items": "流量提升 60%"}],
            "metadata": {"notes": "9倍"},
        }
    )
    metrics = extract_resume_metrics(resume)
    assert metrics == ["10,000QPS", "99.95%", "12.5ms", "2.5万人", "31%", "8毫秒", "60%"]


def test_legacy_summary_and_malformed_numbers_never_emit_suffixes():
    resume = Resume(
        content_json={
            "summary": "延时从 100 ms 到 30 ms，非法 1,00 QPS 或 8.2.6 秒。并发 1，000 人。"
        }
    )
    assert extract_resume_metrics(resume) == ["100ms", "30ms", "1,000人"]
    assert not extract_resume_metrics(None)


def test_job_combines_tags_with_additional_skills_and_keeps_the_required_version():
    required = {
        "text": "Redis 持久化与联合索引",
        "skill_tag": "redis.persistence",
        "must_have": True,
    }
    optional = {"text": "会维护联合索引", "must_have": False}
    job = JobDescription(parsed_requirements=[None, required, optional])
    topics = _required_topics(job)
    assert topics["redis.persistence"] == required
    assert topics["database.index_design"] == required


async def test_recovered_answers_and_skips_do_not_consume_a_sprint_slot(
    client, db_session, api_user
):
    job = JobDescription(
        company="测试",
        title="产品经理",
        role_category="pm",
        user_id=api_user.id,
        raw_text="用户调研",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(job_id=job.id, user_id=api_user.id, stage="interview_1")
    db_session.add(application)
    await db_session.flush()
    session = InterviewSession(
        user_id=api_user.id,
        application_id=application.id,
        session_kind="mock_interview",
        status="completed",
        completed_at=datetime.now(UTC),
    )
    db_session.add(session)
    await db_session.flush()
    for index, (key, flags) in enumerate(
        [
            (
                "beh.tradeoff",
                {"retry_score": 90, "retry_answer_text": "比较后决定先发布只读版本。"},
            ),
            ("beh.troubleshoot", {"evaluation_json": {"provisional": True}}),
            ("beh.conflict", {"evaluation_json": {"skipped": True}}),
            ("beh.motivation", {}),
        ],
        1,
    ):
        db_session.add(
            InterviewTurn(
                session_id=session.id,
                turn_index=index,
                topic_key=key,
                quota_type="behavior",
                question_text="请谈谈你选择岗位的原因",
                difficulty_level=2,
                score=25,
                answer_text="不知道",
                **flags,
            )
        )
    await db_session.commit()
    res = await client.post(f"/api/v1/sprint/{application.id}/generate")
    questions = res.json()["data"]["content"]["top_questions"]
    assert questions[0]["topic_key"] == "beh.motivation"
