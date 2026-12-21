"""Check the document used by real session planning, including mid-flight changes."""

from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.responses import APIError
from app.models import Application, InterviewSession, JobDescription, Resume, User
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine import sessions
from app.services.resume_revisions import make_revision

SESSIONS = "/api/v1/interviews/sessions"


def content(project):
    return {"projects": [{"id": "p", "name": project, "tech_stack": ["Redis 持久化", "AOF"]}]}


async def setup_documents(db, user):
    job = JobDescription(
        user_id=user.id,
        company="青松",
        title="后端开发",
        role_category="backend",
        raw_text="后端开发",
        parsed_requirements=[],
    )
    doc = Resume(
        user_id=user.id,
        title="主简历",
        content_json=content("投递稿"),
        style_config={},
        is_primary=True,
    )
    db.add_all([doc, job])
    await db.flush()
    initial = make_revision(doc, "投递版")
    doc.version = 2
    doc.content_json = content("编辑稿")
    draft = make_revision(doc, "编辑稿")
    db.add_all([initial, draft])
    await db.flush()
    row = Application(
        user_id=user.id,
        job_id=job.id,
        stage="applied",
        resume_id=doc.id,
        resume_revision_id=initial.id,
    )
    db.add(row)
    await db.flush()
    return row, draft


async def start(client, **selection):
    response = await client.post(SESSIONS, json={"role_category": "backend", **selection})
    assert response.status_code == 201, response.text
    return response.json()["data"]["session"]


@pytest.mark.parametrize("explicit", [False, True])
async def test_interview_keeps_the_application_document_after_edits(
    db_session, api_user, client, explicit
):
    row, draft = await setup_documents(db_session, api_user)
    selection = {"application_id": str(row.id)}
    if explicit:
        selection["resume_id"] = str(row.resume_id)
    session = await start(client, **selection)
    saved = await db_session.get(InterviewSession, UUID(session["id"]))
    excerpts = [slot["resume_excerpt"] for slot in saved.blueprint_json["slots"]]
    assert any("投递稿" in text for text in excerpts)
    assert all("编辑稿" not in text for text in excerpts)
    assert session["blueprint"]["resume_revision_id"] == str(row.resume_revision_id)
    assert session["blueprint"]["resume_version"] == 1
    assert all("resume_excerpt" not in slot for slot in session["blueprint"]["slots"])

    row.resume_revision_id = draft.id
    await db_session.commit()
    current = await start(client, **selection)
    assert current["blueprint"]["resume_revision_id"] == str(draft.id)
    assert current["blueprint"]["resume_version"] == 2
    reopened = await client.get(f"{SESSIONS}/{session['id']}")
    assert reopened.json()["data"]["session"]["blueprint"] == session["blueprint"]


async def test_no_selection_and_unconfirmed_history_are_distinct(db_session, api_user, client):
    row, _ = await setup_documents(db_session, api_user)
    resume_id = str(row.resume_id)
    row.resume_revision_id = None
    await db_session.commit()
    unknown = await start(client, application_id=str(row.id))
    assert unknown["resume_id"] is None
    assert not unknown["blueprint"].get("resume_revision_id")
    assert all(slot["quota_type"] != "resume" for slot in unknown["blueprint"]["slots"])
    row.resume_id = None
    await db_session.commit()
    for session in (await start(client), await start(client, application_id=str(row.id))):
        assert session["resume_id"] == resume_id
        assert not session["blueprint"].get("resume_revision_id")


async def test_rebinding_during_question_generation_rejects_stale_session(test_engine, monkeypatch):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(name="候选人", email="race@example.org", password_hash="x")
        db.add(user)
        await db.flush()
        row, draft = await setup_documents(db, user)
    generate = sessions.generate_questions

    async def change_version(*args, **kwargs):
        async with factory.begin() as other:
            await other.execute(
                update(Application)
                .where(Application.id == row.id)
                .values(resume_revision_id=draft.id)
            )
        return await generate(*args, **kwargs)

    monkeypatch.setattr(sessions, "generate_questions", change_version)
    async with factory() as db:
        with pytest.raises(APIError) as failure:
            await sessions.create_interview_session(
                db, user=user, body=InterviewSessionCreateBody(application_id=row.id)
            )
        assert failure.value.status_code == 409
        assert await db.scalar(select(InterviewSession.id)) is None
