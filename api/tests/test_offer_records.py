from uuid import uuid4

import pytest

from app.models import Application, JobDescription, Offer, User

BASE = "/api/v1/offers"
ITEM = {"company": "云杉", "role": "工程师", "base_monthly_k": 19, "notes": "试用期全额"}


async def _card(db, owner):
    job = JobDescription(
        user_id=owner.id,
        company="云杉",
        title="工程师",
        role_category="backend",
        raw_text="后端",
        parsed_requirements=[],
    )
    db.add(job)
    await db.flush()
    card = Application(user_id=owner.id, job_id=job.id, stage="offer")
    db.add(card)
    await db.commit()
    return str(card.id)


async def test_partial_edit_conflict_and_unlink(client, api_user, db_session):
    link = await _card(db_session, api_user)
    saved = (await client.post(BASE, json=ITEM | {"application_id": link})).json()["data"]
    assert saved["application_id"] == link
    url = BASE + "/" + saved["id"]
    revision = {"expected_updated_at": saved["updated_at"]}
    new = (
        await client.patch(url, json=revision | {"base_monthly_k": 26, "role": " 高级开发 "})
    ).json()["data"]
    assert new["updated_at"] != saved["updated_at"]
    assert new["created_at"] == saved["created_at"]
    assert new["annual_cash_k"] == 390 and new["application_id"] == link
    assert new["role"] == "高级开发" and new["notes"] == ITEM["notes"]
    assert (await client.patch(url, json=revision | {"company": "错误覆盖"})).status_code == 409
    assert (await client.get(BASE)).json()["data"]["items"] == [new]
    assert (await client.patch(url, json={"application_id": None})).json()["data"][
        "application_id"
    ] is None
    assert (await client.patch(url, json={"application_id": link})).json()["data"][
        "application_id"
    ] == link
    assert (await client.delete("/api/v1/applications/" + link)).status_code == 200
    row = (await client.get(BASE)).json()["data"]["items"][0]
    assert (
        row["application_id"] is None and row["id"] == saved["id"] and row["annual_cash_k"] == 390
    )


async def test_foreign_offer_and_application_are_never_accessible(client, api_user, db_session):
    peer = User(name="另一用户", email="else@example.org", password_hash="unused")
    db_session.add(peer)
    await db_session.flush()
    foreign = await _card(db_session, peer)
    other_offer = Offer(user_id=peer.id, details=ITEM)
    db_session.add(other_offer)
    await db_session.commit()
    assert (await client.post(BASE, json=ITEM | {"application_id": foreign})).status_code == 404
    saved = (await client.post(BASE, json=ITEM)).json()["data"]
    assert (
        await client.patch(BASE + "/" + saved["id"], json={"application_id": foreign})
    ).status_code == 404
    for key in ("missing", str(uuid4()), str(other_offer.id)):
        assert (await client.patch(BASE + "/" + key, json={"role": "改"})).status_code == 404
        assert (await client.delete(BASE + "/" + key)).status_code == 404
    assert (await client.get(BASE)).json()["data"]["items"] == [saved]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"role": "  "},
        {"growth_score": 101},
        {"months": None},
        {"company": None},
        {"user_id": str(uuid4())},
        {"application_id": "not-a-uuid"},
    ],
)
async def test_reject_bad_edit_without_changing_offer(client, api_user, payload):
    saved = (await client.post(BASE, json=ITEM)).json()["data"]
    assert (await client.patch(BASE + "/" + saved["id"], json=payload)).status_code == 400
    assert (await client.get(BASE)).json()["data"]["items"] == [saved]


async def test_invalid_legacy_records_do_not_affect_scores(client, api_user, db_session):
    malformed = Offer(user_id=api_user.id, details=ITEM | {"base_monthly_k": "unknown"})
    db_session.add(malformed)
    await db_session.commit()
    saved = (await client.post(BASE, json=ITEM)).json()["data"]
    assert (await client.get(BASE)).json()["data"]["items"] == [saved]
    assert await db_session.get(Offer, malformed.id)
