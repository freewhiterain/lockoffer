"""A saved application points at one owned document, independently of the editor."""

from uuid import UUID

import pytest
from sqlalchemy import select

from app.models import Application, JobDescription, Resume, ResumeRevision, User
from app.services.application_resumes import load_application_resume
from app.services.resume_revisions import make_revision

APPLICATIONS = "/api/v1/applications"
RESUMES = "/api/v1/resumes"


@pytest.fixture
async def job(db_session, api_user):
    row = JobDescription(
        user_id=api_user.id,
        title="后端研发",
        company="青松",
        role_category="backend",
        raw_text="服务开发",
        parsed_requirements=[],
    )
    db_session.add(row)
    await db_session.commit()
    return row


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


async def only_card(client):
    board = data(await client.get(f"{APPLICATIONS}/board"))
    [card] = [item for column in board["columns"] for item in column["items"]]
    return card


async def test_editing_draft_and_following_up_never_replace_sent_revision(client, job):
    resume = data(await client.post(RESUMES, json={"title": "投递原稿"}), 201)
    path = f"{RESUMES}/{resume['id']}"
    [revision] = data(await client.get(f"{path}/revisions"))
    selection = {"resume_id": resume["id"]}
    card = data(await client.post(APPLICATIONS, json={"job_id": str(job.id), **selection}), 201)
    assert card["resume_revision_id"] == revision["id"]
    assert card["latest_resume_version"] == card["resume_version"] == 1
    url = f"{APPLICATIONS}/{card['id']}"
    data(await client.patch(path, json={"title": "后续草稿", "expected_version": 1}))
    for current in (
        await only_card(client),
        data(await client.patch(url, json={"notes": "应邀面试"})),
        data(await client.patch(url, json={**selection, "notes": "周四"})),
        data(
            await client.patch(f"{url}/move", json={"target_stage": "applied", "target_order": 0})
        ),
    ):
        assert current["resume_revision_id"] == revision["id"]
        assert current["resume_title"] == "投递原稿"
        assert current["resume_version"] == 1
        assert current["latest_resume_version"] == 2
    stale = {**selection, "expected_resume_version": 1, "notes": "不应写入"}
    for rejected in (
        await client.post(APPLICATIONS, json={"job_id": str(job.id), **stale}),
        await client.patch(url, json=stale),
    ):
        assert data(rejected, 409) == {"current_version": 2, "expected_version": 1}
        assert rejected.json()["code"] == 40902
    unchanged = await only_card(client)
    assert unchanged["notes"] == "周四"
    assert unchanged["resume_revision_id"] == revision["id"]

    confirmed = data(await client.patch(url, json={**selection, "expected_resume_version": 2}))
    assert confirmed["resume_revision_id"] == data(await client.get(f"{path}/revisions"))[0]["id"]
    assert confirmed["resume_version"] == 2
    assert confirmed["resume_title"] == "后续草稿"
    other = data(await client.post(RESUMES, json={"title": "另一份简历"}), 201)
    changed = data(await client.patch(url, json={"resume_id": other["id"]}))
    assert changed["resume_id"] == other["id"]
    assert changed["resume_revision_id"] != confirmed["resume_revision_id"]
    assert changed["resume_version"] == 1
    unlinked = data(await client.patch(url, json={"resume_id": None}))
    assert all(
        unlinked[key] is None
        for key in (
            "resume_id",
            "resume_revision_id",
            "resume_version",
            "resume_title",
            "latest_resume_version",
        )
    )


async def test_historical_application_stays_unconfirmed_until_explicit_selection(
    client, db_session, job
):
    resume = Resume(user_id=job.user_id, title="现有稿", content_json={}, style_config={})
    db_session.add(resume)
    await db_session.flush()
    old = Application(user_id=job.user_id, job_id=job.id, resume_id=resume.id, stage="applied")
    db_session.add(old)
    await db_session.commit()
    url = f"{APPLICATIONS}/{old.id}"
    selection = {"resume_id": str(resume.id)}
    assert await load_application_resume(db_session, application=old, user_id=job.user_id) is None
    for current in (await only_card(client), data(await client.patch(url, json=selection))):
        assert current["resume_id"] == str(resume.id)
        assert current["resume_revision_id"] is current["resume_version"] is None
        assert current["latest_resume_version"] == 1

    for invalid in (
        {"expected_resume_version": 1},
        {"resume_id": None, "expected_resume_version": 1},
        {**selection, "expected_resume_version": 0},
        {**selection, "expected_resume_version": True},
        {**selection, "resume_revision_id": str(resume.id)},
    ):
        data(await client.patch(url, json=invalid), 400)
        data(await client.post(APPLICATIONS, json={"job_id": str(job.id), **invalid}), 400)
    assert await db_session.scalar(select(ResumeRevision.id)) is None

    confirmed = data(await client.patch(url, json={**selection, "expected_resume_version": 1}))
    [snapshot] = data(await client.get(f"{RESUMES}/{resume.id}/revisions"))
    assert confirmed["resume_revision_id"] == snapshot["id"]
    assert confirmed["resume_version"] == snapshot["version"] == 1


async def test_cross_owner_and_mismatched_revision_do_not_leak_into_card(client, db_session, job):
    foreign = User(name="另一用户", email="other@example.org", password_hash="x")
    db_session.add(foreign)
    await db_session.flush()
    doc = Resume(user_id=foreign.id, title="不可见", content_json={}, style_config={})
    db_session.add(doc)
    await db_session.flush()
    revision = make_revision(doc, "其他用户的历史简历")
    db_session.add(revision)
    await db_session.commit()
    payload = {"resume_id": str(doc.id), "expected_resume_version": 1}
    data(await client.post(APPLICATIONS, json={"job_id": str(job.id), **payload}), 404)
    own = data(await client.post(RESUMES, json={"title": "本人简历"}), 201)
    damaged = Application(
        user_id=job.user_id,
        job_id=job.id,
        resume_id=UUID(own["id"]),
        resume_revision_id=revision.id,
        stage="applied",
    )
    db_session.add(damaged)
    await db_session.commit()
    data(await client.patch(f"{APPLICATIONS}/{damaged.id}", json=payload), 404)
    visible = await only_card(client)
    assert visible["resume_title"] == own["title"]
    assert visible["resume_revision_id"] is visible["resume_version"] is None
    for user_id in (job.user_id, foreign.id):
        assert (
            await load_application_resume(db_session, application=damaged, user_id=user_id) is None
        )


async def test_context_reads_snapshot_without_mutating_editor_or_history(client, db_session, job):
    original = {"title": "原稿", "content_json": {"basics": {"headline": "投递时的经历"}}}
    resume = data(await client.post(RESUMES, json=original), 201)
    selection = {"resume_id": resume["id"], "job_id": str(job.id), "expected_resume_version": 1}
    card = data(await client.post(APPLICATIONS, json=selection), 201)
    row = await db_session.get(Application, UUID(card["id"]))
    changed = {"content_json": {"basics": {"headline": "新经历"}}, "expected_version": 1}
    data(await client.patch(f"{RESUMES}/{resume['id']}", json=changed))
    draft = await db_session.get(Resume, row.resume_id)
    sent = await load_application_resume(db_session, application=row, user_id=job.user_id)
    assert sent is not None and sent is not draft and sent not in db_session
    assert sent.id == draft.id
    assert sent.version == 1 and draft.version == 2
    assert sent.content_json["basics"]["headline"] == "投递时的经历"
    sent.content_json["basics"]["headline"] = "局部修改"
    again = await load_application_resume(db_session, application=row, user_id=job.user_id)
    assert again.content_json["basics"]["headline"] == "投递时的经历"
    assert draft.content_json["basics"]["headline"] == "新经历"
    assert not db_session.dirty
