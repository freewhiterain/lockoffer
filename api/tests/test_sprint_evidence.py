from datetime import UTC, datetime
from types import SimpleNamespace

from app.models import Application, InterviewSession, InterviewTurn, JobDescription, Resume
from app.providers.llm import MockLLMProvider
from app.services.interview_engine import sprint
from app.services.interview_engine.sprint import _required_topics
from app.services.interview_engine.sprint_evidence import extract_resume_metrics, topic_excerpts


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
    assert [q["topic_key"] for q in questions if q["basis"] == "近期失分"] == ["beh.motivation"]
    assert all(q["resume_evidence"] is None for q in questions)
    assert len({tuple(q["answer_skeleton"]) for q in questions}) == len(questions)


def test_only_match_individual_bullets_and_never_other_fields():
    resume = Resume(
        content_json={
            "projects": [
                {
                    "name": "月湾",
                    "tech_stack": ["Redis 持久化"],
                    "bullets": [
                        {"text": "为订单查询设计联合索引，耗时减少 31%。"},
                        {"text": "Redis 持久化，联系人 13800000000"},
                        {"text": "恢复压测使用 AOF，耗时缩短 12%。"},
                        {"text": "无关功能上线，覆盖 2 万人。"},
                    ],
                }
            ],
            "basics": {"email": "old@example.org"},
        }
    )
    evidence = topic_excerpts(resume)
    assert evidence["redis.persistence"] == "月湾 · 恢复压测使用 AOF，耗时缩短 12%。"
    assert "31%" in evidence["database.index_design"]
    assert all(x not in str(evidence) for x in ["@", "13800000000", "2 万人"])
    assert topic_excerpts(None) == {}


async def test_preparation_uses_selected_model_and_only_matched_claims(monkeypatch):
    class RecordingProvider(MockLLMProvider):
        async def complete_structured(self, messages, **kwargs):
            self.call = (messages, kwargs["model"])
            raise ValueError("exercise local fallback")

    llm = RecordingProvider()
    resolved = SimpleNamespace(profile_id="demo", provider=llm, model_strong="strong-choice")
    monkeypatch.setattr(sprint, "resolve_user_llm", lambda user: resolved)
    topics = sprint._SprintTopics("campus")
    topics.add_requirements({"redis.persistence": {"text": "熟悉持久化", "must_have": True}})
    selected = topics.select("backend")[:1]
    excerpt = "月湾 · 通过 AOF 演练恢复。"
    [question] = await sprint._top_questions(
        selected, {"redis.persistence": excerpt, "mysql.index": "无关经历"}, None
    )
    messages, model = llm.call
    assert model == "strong-choice" and excerpt in str(messages)
    assert "无关经历" not in str(messages)
    assert question["basis"] == "岗位必备" and question["resume_evidence"] == excerpt
    assert any("落盘" in p for p in question["answer_skeleton"])
