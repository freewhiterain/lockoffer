"""Check rejected board and calendar writes against the stored records."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models import Application, InterviewSchedule, JobDescription

APPLICATIONS = "/api/v1/applications"
SCHEDULES = "/api/v1/schedules"
START = datetime(2030, 5, 6, 9, tzinfo=UTC)
HOUR = timedelta(hours=1)


pytestmark = pytest.mark.usefixtures("api_user")


def _error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code and body["message"]
    assert body["request_id"] == response.headers["X-Request-ID"]
    if status != 409:
        assert body["data"] is None
    return body["data"]


@pytest.fixture
async def card(db_session, api_user):
    job = JobDescription(
        user_id=api_user.id,
        company="青松",
        title="后端",
        role_category="backend",
        raw_text="后端岗位",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    row = Application(user_id=api_user.id, job_id=job.id, stage="applied", notes="原备注")
    db_session.add(row)
    await db_session.commit()
    return row


async def test_missing_resume_prevents_creation_and_partial_edit(client, db_session, card):
    changes = {"resume_id": str(uuid4()), "notes": "修改备注"}
    create = await client.post(APPLICATIONS, json={"job_id": str(card.job_id), **changes})
    _error(create, 404, 40401)
    patch = await client.patch(f"{APPLICATIONS}/{card.id}", json=changes)
    _error(patch, 404, 40401)
    rows = await db_session.execute(
        select(Application.id, Application.resume_id, Application.notes)
    )
    assert rows.all() == [(card.id, None, "原备注")]


async def test_rejected_moves_preserve_board_order(client, db_session, card):
    move = {"target_stage": "interview_1", "target_order": 0}
    missing = await client.patch(f"{APPLICATIONS}/{uuid4()}/move", json=move)
    _error(missing, 404, 40401)
    url = f"{APPLICATIONS}/{card.id}"
    invalid = await client.patch(f"{url}/move", json={**move, "target_order": -1})
    _error(invalid, 400, 40001)
    _error(await client.patch(url, json={"stage": "offer"}), 400, 40001)
    await db_session.refresh(card)
    assert (card.stage, card.position_order) == ("applied", 0)


def _event(start=START, status="upcoming"):
    return {
        "title": "技术面",
        "event_type": "interview",
        "status": status,
        "start_at": start.isoformat(),
        "end_at": (start + HOUR).isoformat(),
    }


async def test_missing_application_prevents_schedule_creation(client, db_session):
    payload = {**_event(), "application_id": str(uuid4())}
    _error(await client.post(SCHEDULES, json=payload), 404, 40401)
    assert await db_session.scalar(select(InterviewSchedule.id)) is None


@pytest.mark.parametrize(
    "changes, status, code",
    [
        ({"application_id": str(uuid4())}, 404, 40401),
        ({"start_at": None}, 400, 40001),
        ({"end_at": START.isoformat()}, 400, 40001),
        ({"status": "pending"}, 400, 40001),
    ],
)
async def test_bad_patch_never_overwrites_schedule(client, db_session, changes, status, code):
    created = await client.post(SCHEDULES, json=_event())
    assert created.status_code == 201
    url = f"{SCHEDULES}/{created.json()['data']['id']}"
    _error(await client.patch(url, json={"title": "新标题", **changes}), status, code)
    row = (await db_session.scalars(select(InterviewSchedule))).one()
    await db_session.refresh(row)
    assert row.application_id is None and row.title == "技术面"
    assert (row.status, row.start_at, row.end_at) == ("upcoming", START, START + HOUR)


async def test_reactivation_suggests_slot_after_adjacent_events(client, db_session):
    cancelled = await client.post(SCHEDULES, json=_event(status="cancelled"))
    first = await client.post(SCHEDULES, json=_event())
    later = await client.post(SCHEDULES, json=_event(START + HOUR))
    assert cancelled.status_code == first.status_code == later.status_code == 201
    url = f"{SCHEDULES}/{cancelled.json()['data']['id']}"
    conflict = await client.patch(url, json={"status": "upcoming"})
    details = _error(conflict, 409, 40901)
    assert [item["id"] for item in details["conflicting_events"]] == [first.json()["data"]["id"]]
    assert details["next_available"] == {
        "start_at": (START + 2 * HOUR).isoformat(),
        "end_at": (START + 3 * HOUR).isoformat(),
    }
    statuses = await db_session.scalars(select(InterviewSchedule.status))
    assert sorted(statuses) == ["cancelled", "upcoming", "upcoming"]


async def test_dashboard_prefers_a_linked_interview_only_on_a_time_tie(client, db_session, card):
    # Give the unlinked entry a smaller UUID so ID ordering alone cannot pass this case.
    now = datetime.now(UTC)
    start = now + 24 * HOUR
    linked, standalone = [
        InterviewSchedule(
            id=UUID(int=n),
            user_id=card.user_id,
            application_id=link,
            title=title,
            event_type="interview",
            start_at=start,
            end_at=start + HOUR,
        )
        for n, link, title in [(2, card.id, "岗位面试"), (1, None, "独立面试")]
    ]
    db_session.add_all([linked, standalone])
    await db_session.commit()

    overview = await client.get("/api/v1/dashboard/overview")
    urgent = overview.json()["data"]["urgent_interview"]
    assert urgent["application_id"] == str(card.id)
    assert urgent["sprint_href"] == f"/sprint/{card.id}"

    standalone.start_at = start - 2 * HOUR
    standalone.end_at = start - HOUR
    await db_session.commit()
    changed = await client.get("/api/v1/dashboard/overview")
    urgent = changed.json()["data"]["urgent_interview"]
    assert urgent["title"] == standalone.title and urgent["application_id"] is None
