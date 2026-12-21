from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_token
from app.models import (
    Application,
    InterviewSchedule,
    InterviewSession,
    JobDescription,
    KnowledgeEdge,
    KnowledgeState,
    LibraryDocument,
    MemoryIssue,
    MemoryObservation,
    MemorySource,
    Resume,
    User,
)


async def make_user(db: AsyncSession, email: str) -> tuple[User, dict[str, str]]:
    user = User(email=email, password_hash="not-used", name=email.split("@")[0])
    db.add(user)
    await db.flush()
    token = create_token(
        str(user.id),
        token_type="access",
        settings=get_settings(),
    )
    return user, {"Authorization": f"Bearer {token}"}


def envelope(response, *, code: int = 0) -> dict:
    body = response.json()
    assert set(body) == {"code", "message", "data", "request_id"}
    assert body["code"] == code
    assert body["request_id"]
    return body["data"]


@pytest.mark.asyncio
async def test_overview_is_user_scoped_and_aggregates_home_cards(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_a, headers_a = await make_user(db_session, "overview-a@example.com")
    user_b, _ = await make_user(db_session, "overview-b@example.com")
    now = datetime.now(UTC)

    db_session.add_all(
        [
            KnowledgeState(
                user_id=user_a.id,
                topic_key="redis.persistence",
                topic_label="Redis 持久化",
                domain_group="缓存与中间件",
                mastery_score=91,
                status="mastered",
                prob_below_threshold=0.05,
            ),
            KnowledgeState(
                user_id=user_b.id,
                topic_key="private.topic",
                topic_label="私有考点",
                domain_group="私有分组",
                mastery_score=99,
                status="mastered",
                prob_below_threshold=0.01,
            ),
            MemoryIssue(
                issue_key="a:redis.persistence:gap",
                user_id=user_a.id,
                issue_type="knowledge_gap",
                topic_key="redis.persistence",
                title="补充持久化恢复顺序",
                evidence_ids=[],
                severity="medium",
                status="open",
            ),
            MemoryIssue(
                issue_key="b:private:gap",
                user_id=user_b.id,
                issue_type="knowledge_gap",
                topic_key="private.topic",
                title="不得泄漏的缺口",
                evidence_ids=[],
                severity="high",
                status="open",
            ),
        ]
    )

    job = JobDescription(
        user_id=user_a.id,
        company="青松科技",
        title="后端开发二面",
        role_category="backend",
        raw_text="后端岗位",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(
        user_id=user_a.id,
        job_id=job.id,
        stage="interview_2",
        position_order=1,
    )
    db_session.add(application)
    await db_session.flush()
    db_session.add_all(
        [
            InterviewSchedule(
                user_id=user_a.id,
                application_id=application.id,
                title="笔试结果通知",
                event_type="result_notice",
                start_at=now + timedelta(hours=3),
                end_at=now + timedelta(hours=4),
                status="upcoming",
            ),
            InterviewSchedule(
                user_id=user_a.id,
                application_id=application.id,
                title="后端开发二面",
                event_type="interview",
                start_at=now + timedelta(hours=36),
                end_at=now + timedelta(hours=37),
                status="upcoming",
            ),
            InterviewSession(
                user_id=user_a.id,
                session_kind="mock",
                status="completed",
                total_score=82,
                created_at=now - timedelta(hours=1),
                completed_at=now - timedelta(minutes=50),
            ),
            InterviewSession(
                user_id=user_b.id,
                session_kind="mock",
                status="completed",
                total_score=99,
                created_at=now,
                completed_at=now,
            ),
            Resume(
                user_id=user_a.id,
                title="后端研发主简历",
                content_json={"profile": {"name": "A"}},
                style_config={},
                is_primary=True,
            ),
            Resume(
                user_id=user_b.id,
                title="B 的私有简历",
                content_json={"profile": {"name": "B"}},
                style_config={},
            ),
            LibraryDocument(
                user_id=user_a.id,
                folder="interview",
                title="Redis 复习笔记",
                file_type="md",
                file_url="local://redis.md",
                file_size_bytes=1024,
                parse_status="completed",
                chunk_count=2,
            ),
            LibraryDocument(
                user_id=user_b.id,
                folder="private",
                title="B 的私有资料",
                file_type="md",
                file_url="local://private.md",
                file_size_bytes=512,
                parse_status="completed",
                chunk_count=1,
            ),
        ]
    )
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/overview", headers=headers_a)

    assert response.status_code == 200
    overview = envelope(response)
    assert set(overview) == {
        "headline",
        "urgent_interview",
        "timeline",
        "quick_cards",
        "open_issues_count",
    }
    assert "Redis 持久化" in overview["headline"]["title"]
    assert overview["urgent_interview"]["application_id"] == str(application.id)
    assert overview["urgent_interview"]["company"] == "青松科技"
    assert overview["urgent_interview"]["hours_left"] == 36
    assert overview["urgent_interview"]["title"] == "后端开发二面"
    assert "共 1 场" in overview["quick_cards"]["schedule"]["summary"]
    assert len(overview["timeline"]) == 1
    assert "82" in overview["timeline"][0]["title"]
    assert overview["open_issues_count"] == 1
    assert set(overview["quick_cards"]) == {
        "schedule",
        "interviews",
        "resumes",
        "board",
        "library",
    }
    assert "99" not in overview["quick_cards"]["interviews"]["summary"]
    assert overview["quick_cards"]["interviews"]["summary"] == "已练 1 场 · 上一场 82 分"
    assert "B 的私有资料" not in str(overview)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stage", "visible", "active", "interviewed"),
    [
        ("archived", "archived", 0, 0),
        ("resume_screen", "screening", 1, 0),
        ("unknown", "archived", 0, 0),
        ("hr", "hr", 1, 1),
        ("offer", "offer", 0, 1),
    ],
)
async def test_overview_and_board_classify_stages_identically(
    client: AsyncClient,
    db_session: AsyncSession,
    stage: str,
    visible: str,
    active: int,
    interviewed: int,
) -> None:
    user, headers = await make_user(db_session, "archived-dashboard@example.com")
    job = JobDescription(
        user_id=user.id,
        company="Archived Co",
        title="Backend Engineer",
        role_category="backend",
        raw_text="Backend Engineer role description",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    db_session.add(
        Application(
            user_id=user.id,
            job_id=job.id,
            stage=stage,
            position_order=0,
        )
    )
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/overview", headers=headers)

    assert response.status_code == 200
    summary = envelope(response)["quick_cards"]["board"]["summary"]
    assert summary == f"进行中 {active} · 当前面试或 Offer {interviewed}"
    board = envelope(await client.get("/api/v1/applications/board", headers=headers))
    assert board["metrics"]["active"] == active
    assert board["metrics"]["interviewed"] == interviewed
    assert [item["stage"] for col in board["columns"] for item in col["items"]] == [visible]


def _topic(user, key, status, score, *, assessed=None):
    return KnowledgeState(
        user_id=user.id,
        topic_key=key,
        topic_label=f"考点 {key}",
        domain_group="测试",
        status=status,
        mastery_score=score,
        prob_below_threshold=0.5,
        direct_question_count_180d=2 if assessed else 0,
        last_assessed_at=assessed,
    )


async def test_dashboard_practice_follows_review_priority_and_limits_to_three(
    client, db_session, api_user
):
    now = datetime.now(UTC)
    due = now - timedelta(days=4)
    db_session.add_all(
        [
            _topic(api_user, "data.sql", "gap", 10, assessed=now),
            _topic(api_user, "mysql.index", "at_risk", 37, assessed=due),
            _topic(api_user, "redis.persistence", "gap", 45, assessed=due),
            _topic(api_user, "js.event_loop", "unassessed", 22, assessed=due),
            _topic(api_user, "redis.lock", "gap", 5),
        ]
    )
    await db_session.commit()
    queue = envelope(await client.get("/api/v1/memory/review-queue"))["items"]
    headline = envelope(await client.get("/api/v1/dashboard/overview"))["headline"]
    topics = headline["practice_topics"]
    assert len(topics) == 3
    for topic, review in zip(topics, queue[:3], strict=True):
        assert topic == {
            "topic_key": review["topic_key"],
            "topic_label": review["topic_label"],
            "mastery_score": review["mastery_score"],
            "status": review["status"],
            "href": f"/interviews?focus={review['topic_key']}",
        }
    assert topics[0]["topic_key"] == "redis.persistence"
    assert topics[0]["topic_label"] in headline["title"]
    assert headline["primary_cta"]["href"] == topics[0]["href"]
    assert "已到复习时间" in headline["subtitle"]


async def test_practice_fallback_only_links_supported_topics(client, db_session, api_user):
    db_session.add(_topic(api_user, "obsolete.topic", "gap", 1))
    await db_session.commit()
    headline = envelope(await client.get("/api/v1/dashboard/overview"))["headline"]
    assert headline["practice_topics"] == []
    assert headline["primary_cta"]["href"] == "/interviews"

    db_session.add_all(
        [
            _topic(api_user, "mysql.index", "mastered", 98),
            _topic(api_user, "redis.persistence", "proficient", 78),
        ]
    )
    await db_session.commit()
    headline = envelope(await client.get("/api/v1/dashboard/overview"))["headline"]
    assert [t["topic_key"] for t in headline["practice_topics"]] == [
        "redis.persistence",
        "mysql.index",
    ]
    assert headline["primary_cta"]["href"] == "/interviews?focus=redis.persistence"


async def test_finishing_without_answers_keeps_the_report_but_no_practice_score(client, api_user):
    sessions = "/api/v1/interviews/sessions"
    practice = envelope(await client.post(sessions, json={"total_questions": 1}))
    session_id = practice["session"]["id"]
    report = envelope(await client.post(f"{sessions}/{session_id}/finish"))["report"]
    assert report["answered_count"] == 0
    overview = envelope(await client.get("/api/v1/dashboard/overview"))
    assert overview["quick_cards"]["interviews"]["summary"] == "已练 0 场"
    (item,) = overview["timeline"]
    assert item["href"] == f"/interviews/{session_id}/report"
    assert "未作答" in item["title"]


async def test_unanswered_mocks_and_recordings_preserve_reports_without_inflating_practice(
    client, db_session, api_user
):
    now = datetime.now(UTC)

    def session(minutes, score, kind="mock_interview", **report):
        return InterviewSession(
            user_id=api_user.id,
            session_kind=kind,
            status="completed",
            total_score=score,
            completed_at=now - timedelta(minutes=minutes),
            report_json=report,
        )

    skipped = session(1, 0, answered_count=0)
    audio = session(2, 99, "real_audio_review", is_demo=False)
    db_session.add_all([skipped, audio, session(0, 98, is_demo=True)])
    await db_session.commit()
    overview = envelope(await client.get("/api/v1/dashboard/overview"))
    first, second = overview["timeline"]
    assert "未作答" in first["title"] and "0 分" not in first["title"]
    assert first["href"] == f"/interviews/{skipped.id}/report"
    assert second["id"] == str(audio.id) and "录音" in second["title"]
    assert overview["quick_cards"]["interviews"]["summary"] == "已练 0 场"

    db_session.add_all(
        [session(n, 0, answered_count=0) for n in range(3, 6)]
        + [session(6, 82, "mock"), session(7, 0, answered_count=1)]
    )
    await db_session.commit()
    overview = envelope(await client.get("/api/v1/dashboard/overview"))
    assert len(overview["timeline"]) == 5
    assert overview["quick_cards"]["interviews"]["summary"] == "已练 2 场 · 上一场 82 分"

    db_session.add(session(0, 67, answered_count=1, has_provisional_grades=True))
    await db_session.commit()
    overview = envelope(await client.get("/api/v1/dashboard/overview"))
    assert overview["quick_cards"]["interviews"]["summary"] == "已练 3 场 · 上一场估分 67 分"
    assert "估分 67 分" in overview["timeline"][0]["title"]


@pytest.mark.asyncio
async def test_graph_and_node_details_are_user_scoped(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user_a, headers_a = await make_user(db_session, "graph-a@example.com")
    user_b, _ = await make_user(db_session, "graph-b@example.com")
    state = KnowledgeState(
        user_id=user_a.id,
        topic_key="redis.persistence",
        topic_label="Redis 持久化",
        domain_group="缓存与中间件",
        mu=1.1,
        variance=0.2,
        mastery_score=91,
        status="mastered",
        prob_below_threshold=0.05,
    )
    neighbor = KnowledgeState(
        user_id=user_a.id,
        topic_key="redis.lock",
        topic_label="Redis 分布式锁",
        domain_group="缓存与中间件",
        mastery_score=58,
        status="at_risk",
        prob_below_threshold=0.6,
    )
    private_state = KnowledgeState(
        user_id=user_b.id,
        topic_key="private.topic",
        topic_label="B 的私有考点",
        domain_group="私有分组",
        mastery_score=99,
        status="mastered",
        prob_below_threshold=0.01,
    )
    proficient = KnowledgeState(
        user_id=user_a.id,
        topic_key="mysql.index",
        topic_label="MySQL 索引",
        domain_group="数据库",
        mastery_score=78,
        status="proficient",
        prob_below_threshold=0.1,
    )
    db_session.add_all([state, neighbor, proficient, private_state])
    db_session.add(
        KnowledgeEdge(
            user_id=user_a.id,
            source_key=state.topic_key,
            target_key=neighbor.topic_key,
            edge_type="related",
            weight=0.7,
        )
    )
    resume = Resume(
        user_id=user_a.id,
        title="后端项目简历",
        content_json={"profile": {"name": "A"}},
        style_config={},
    )
    db_session.add(resume)
    await db_session.flush()
    source = MemorySource(
        source_key="dashboard-resume-source-a",
        user_id=user_a.id,
        source_type="resume_claim",
        ref_id=resume.id,
        version=1,
        reliability=0.3,
        occurred_at=datetime.now(UTC) - timedelta(days=1),
        content_text="我用 AOF 保证 Redis 数据可恢复。",
    )
    db_session.add(source)
    await db_session.flush()
    db_session.add_all(
        [
            MemoryObservation(
                user_id=user_a.id,
                source_id=source.id,
                observer_version="v1.0",
                topic_key=state.topic_key,
                topic_label=state.topic_label,
                domain_group=state.domain_group,
                observation_type="answer_eval",
                score_normalized=0.91,
                quote="我说明了 AOF 重写期间的数据恢复过程。",
                observed_at=datetime.now(UTC) - timedelta(hours=3),
            ),
            MemoryIssue(
                issue_key="a:redis.persistence:explanation",
                user_id=user_a.id,
                issue_type="knowledge_gap",
                topic_key=state.topic_key,
                title="补充 AOF 重写边界",
                evidence_ids=[
                    str(source.id),
                    "__lockoffer_correction__:补充证据：这里只由用户本人查看",
                ],
                severity="medium",
                status="open",
            ),
            MemoryIssue(
                issue_key="b:private:issue",
                user_id=user_b.id,
                issue_type="knowledge_gap",
                topic_key=private_state.topic_key,
                title="B 的私有问题",
                evidence_ids=[],
                severity="high",
                status="open",
            ),
        ]
    )
    await db_session.commit()

    graph_response = await client.get("/api/v1/dashboard/graph", headers=headers_a)

    assert graph_response.status_code == 200
    graph = envelope(graph_response)
    assert graph["summary"] == {
        "total": 3,
        "mastered": 1,
        "proficient": 1,
        "at_risk": 1,
        "gap": 0,
        "unassessed": 0,
    }
    assert {node["id"] for node in graph["nodes"]} == {
        "redis.persistence",
        "redis.lock",
        "mysql.index",
    }
    assert graph["edges"][0]["source"] == "redis.persistence"
    assert graph["edges"][0]["target"] == "redis.lock"

    detail_response = await client.get(
        "/api/v1/dashboard/graph/node/redis.persistence", headers=headers_a
    )
    assert detail_response.status_code == 200
    detail = envelope(detail_response)
    assert detail["state"]["status"] == "mastered"
    assert [issue["title"] for issue in detail["issues"]] == ["补充 AOF 重写边界"]
    assert detail["issues"][0]["evidence_ids"] == [str(source.id)]
    assert detail["recent_observations"][0]["quote"] == "我说明了 AOF 重写期间的数据恢复过程。"
    assert detail["score_history"][0]["score"] == 0.91
    assert detail["related_resumes"][0]["title"] == "后端项目简历"
    assert "B 的私有" not in str(detail)

    unrelated = await client.get("/api/v1/dashboard/graph/node/mysql.index", headers=headers_a)
    assert envelope(unrelated)["related_resumes"] == []


@pytest.mark.asyncio
async def test_graph_node_not_found_and_dashboard_requires_auth(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    unauthorized = await client.get("/api/v1/dashboard/overview")
    assert unauthorized.status_code == 401
    envelope(unauthorized, code=40101)

    _, headers = await make_user(db_session, "missing-node@example.com")
    missing = await client.get("/api/v1/dashboard/graph/node/unknown.topic", headers=headers)
    assert missing.status_code == 404
    envelope(missing, code=40401)
