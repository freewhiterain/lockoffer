from datetime import UTC, datetime, timedelta

import pytest

from app.models import (
    InterviewSchedule,
    JobDescription,
    KnowledgeEdge,
    KnowledgeState,
    LibraryDocument,
    Resume,
    User,
)

URL = "/api/v1/search"


def _fixtures(user_id):
    now = datetime.now(UTC)
    return [
        Resume(
            user_id=user_id, title="Redis 简历", content_json={"text": "私密内容"}, style_config={}
        ),
        JobDescription(
            user_id=user_id,
            company="Redis",
            title="后端",
            city="上海",
            role_category="backend",
            raw_text="私密内容",
            parsed_requirements=[],
        ),
        LibraryDocument(
            user_id=user_id,
            title="Redis 速记",
            folder="notes",
            file_type="txt",
            file_size_bytes=10,
            file_url="私密内容",
            parse_status="indexed",
        ),
        InterviewSchedule(
            user_id=user_id,
            title="Redis 技术面",
            event_type="interview",
            start_at=now,
            end_at=now + timedelta(hours=1),
            location_or_link="私密内容",
        ),
        KnowledgeState(
            user_id=user_id,
            topic_label="Redis 持久化",
            topic_key="redis.persistence",
            domain_group="缓存",
            status="mastered",
            mastery_score=90,
            prob_below_threshold=0.1,
        ),
    ]


async def test_private_titles_and_links(client, api_user, db_session):
    peer = User(email="search@example.org", name="其他人", password_hash="unused")
    db_session.add(peer)
    await db_session.flush()
    mine = _fixtures(api_user.id)
    db_session.add_all([*mine, *_fixtures(peer.id)])
    await db_session.commit()
    res = await client.post(URL, json={"query": "  reDIS "})
    assert res.status_code == 200, res.text
    entries = res.json()["data"]["items"]
    assert len(entries) == 5
    cv, job, doc, event, topic = mine
    assert {i["kind"]: i["href"] for i in entries} == {
        "resume": f"/resumes/{cv.id}",
        "job": f"/jobs?job_id={job.id}",
        "document": f"/library?document_id={doc.id}",
        "schedule": f"/schedule?event_id={event.id}",
        "topic": "/dashboard?topic=redis.persistence",
    }
    assert "私密内容" not in res.text
    assert (await client.post(URL, json={"query": "私密内容"})).json()["data"]["items"] == []
    doc.parse_status = "failed"
    db_session.add(
        KnowledgeEdge(
            user_id=api_user.id,
            source_key="cache",
            target_key=topic.topic_key,
            edge_type="contains",
        )
    )
    await db_session.commit()
    updated = (await client.post(URL, json={"query": "redis"})).json()["data"]["items"]
    assert {i["kind"] for i in updated} == {"resume", "job", "schedule"}


async def test_rank_and_limit_literal_title_matches(client, api_user, db_session):
    for title in ["测试", "100%_达标", "无关"] + [f"测试记录{i}" for i in range(12)]:
        db_session.add(Resume(user_id=api_user.id, title=title, content_json={}, style_config={}))
    await db_session.commit()
    rows = (await client.post(URL, json={"query": "测试"})).json()["data"]["items"]
    assert len(rows) == 4 and rows[0]["title"] == "测试"
    hits = (await client.post(URL, json={"query": "%_"})).json()["data"]["items"]
    assert [hit["title"] for hit in hits] == ["100%_达标"]


@pytest.mark.parametrize("value", ["", "   ", "x" * 81, "a\x00b"])
async def test_bad_search(client, api_user, value):
    assert (await client.post(URL, json={"query": value})).status_code == 400


async def test_auth_required(client):
    assert (await client.post(URL, json={"query": "职位"})).status_code == 401
