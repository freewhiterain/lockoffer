from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models import MemorySource, Resume, ResumeRevision, User
from app.schemas.resume import TEMPLATE_IDS, ResumeContent, ResumeStyleConfig


def sample_resume() -> dict:
    return {
        "basics": {
            "name": "周行",
            "headline": "后端开发工程师 · 2027 届应届生",
            "phone": "138-0000-0000",
            "email": "zhouxing@example.com",
            "city": "上海",
            "links": [{"label": "GitHub", "url": "https://github.com/example"}],
            "avatar_url": None,
        },
        "section_order": ["education", "internships", "projects", "skills", "awards"],
        "education": [
            {
                "id": "edu_1",
                "school": "XX 大学",
                "degree": "本科 · 计算机科学与技术",
                "start_date": "2023.09",
                "end_date": "2027.06",
                "gpa": "3.82/4.0（前 10%）",
                "highlights": ["核心课程：操作系统、计算机网络、数据库系统"],
            }
        ],
        "internships": [
            {
                "id": "int_1",
                "company": "星河科技",
                "role": "后端开发实习生",
                "start_date": "2026.06",
                "end_date": "2026.09",
                "city": "上海",
                "bullets": [{"id": "b_1", "text": "使用 Kafka 重构订单异步链路。"}],
            }
        ],
        "projects": [
            {
                "id": "proj_1",
                "name": "库存扣减系统",
                "role": "核心开发者",
                "start_date": "2025.11",
                "end_date": "2026.03",
                "tech_stack": ["Go", "Redis"],
                "bullets": [{"id": "b_2", "text": "使用 Redis Lua 实现原子预扣减。"}],
            }
        ],
        "skills": [{"id": "sk_1", "category": "编程语言", "items": "Go、Python"}],
        "awards": [{"id": "aw_1", "title": "区域赛银奖", "date": "2025.11", "detail": ""}],
    }


def test_resume_schema_accepts_document_05_example() -> None:
    content = ResumeContent.model_validate(sample_resume())

    assert content.basics.name == "周行"
    assert content.section_order == ["education", "internships", "projects", "skills", "awards"]
    assert content.projects[0].tech_stack == ["Go", "Redis"]


def test_resume_schema_rejects_unknown_nested_fields() -> None:
    invalid = sample_resume()
    invalid["basics"]["secret_note"] = "must not be silently stored"

    with pytest.raises(ValidationError):
        ResumeContent.model_validate(invalid)


def test_section_order_must_contain_each_section_once() -> None:
    invalid = sample_resume()
    invalid["section_order"] = ["education", "education"]

    with pytest.raises(ValidationError):
        ResumeContent.model_validate(invalid)


def test_resume_style_defaults_and_bounds() -> None:
    style = ResumeStyleConfig()

    assert style.font_family == "noto-sans"
    assert style.font_size_pt == 10.0
    assert style.line_height == 1.42
    assert style.page_margin_mm == 14
    assert style.accent_color == "#0F3D3E"
    assert style.smart_one_page is True
    with pytest.raises(ValidationError):
        ResumeStyleConfig(font_size_pt=5)


def test_template_allowlist_contains_exactly_six_templates() -> None:
    assert TEMPLATE_IDS == (
        "atelier-clean",
        "swiss-editorial",
        "pine-banner",
        "compact-tech",
        "executive-split",
        "academic-minimal",
    )


async def resume_auth(client) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"resume-{uuid4().hex}@example.com",
            "password": "ValidPass123",
            "name": "周行",
        },
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


async def create_resume(client, headers: dict[str, str], *, content: dict | None = None) -> dict:
    response = await client.post(
        "/api/v1/resumes",
        headers=headers,
        json={"title": "后端工程师简历", "content_json": content or sample_resume()},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_create_update_resume_increments_version_and_revision(client, db_session) -> None:
    headers = await resume_auth(client)
    created = await create_resume(client, headers)
    updated_content = sample_resume()
    updated_content["basics"]["headline"] = "资深后端开发工程师"

    response = await client.patch(
        f"/api/v1/resumes/{created['id']}",
        headers=headers,
        json={"content_json": updated_content},
    )

    assert response.status_code == 200
    assert response.json()["data"]["version"] == 2
    assert response.json()["data"]["content_json"]["basics"]["headline"] == "资深后端开发工程师"
    revisions = (
        await db_session.scalars(
            select(ResumeRevision).where(ResumeRevision.resume_id == created["id"])
        )
    ).all()
    assert [revision.version for revision in revisions] == [1, 2]


@pytest.mark.asyncio
async def test_stale_save_and_restore_preserve_latest_revision(client, db_session) -> None:
    headers = await resume_auth(client)
    doc = await create_resume(client, headers)
    path = f"/api/v1/resumes/{doc['id']}"
    first = (await client.get(path, headers=headers)).json()["data"]
    stale = (await client.get(path, headers=headers)).json()["data"]
    first["content_json"]["basics"]["name"] = "林澈"
    stale["content_json"]["basics"]["city"] = "杭州"
    saved = await client.patch(
        path,
        headers=headers,
        json={"expected_version": first["version"], "content_json": first["content_json"]},
    )
    assert saved.status_code == 200
    current = saved.json()["data"]
    assert current["version"] == 2
    outdated_write = {"expected_version": stale["version"], "content_json": stale["content_json"]}
    conflict = await client.patch(path, headers=headers, json=outdated_write)
    assert conflict.status_code == 409
    assert conflict.json()["data"] == {"current_version": 2, "expected_version": 1}
    unversioned = await client.patch(
        path, headers=headers, json={"content_json": stale["content_json"]}
    )
    assert unversioned.status_code == 428
    assert unversioned.json()["data"]["current_version"] == 2
    revisions = (await client.get(f"{path}/revisions", headers=headers)).json()["data"]
    assert [revision["version"] for revision in revisions] == [2, 1]
    restore = f"{path}/revisions/{revisions[1]['id']}/restore"
    assert (await client.post(restore, headers=headers)).status_code == 428
    retry = await client.post(restore, headers=headers, json={"expected_version": 1})
    assert retry.status_code == 409
    no_changes = await client.patch(path, headers=headers, json={"expected_version": 2})
    assert no_changes.status_code == 200
    assert no_changes.json()["data"]["version"] == 2
    latest = (await client.get(path, headers=headers)).json()["data"]
    assert latest["content_json"] == first["content_json"]
    latest["content_json"]["basics"]["city"] = "杭州"
    merged = await client.patch(
        path,
        headers=headers,
        json={"expected_version": latest["version"], "content_json": latest["content_json"]},
    )
    assert merged.status_code == 200
    assert merged.json()["data"]["version"] == 3
    assert merged.json()["data"]["content_json"]["basics"]["name"] == "林澈"

    # Deletion must invalidate the latest source, not upsert a second copy of it.
    assert (await client.delete(path, headers=headers)).status_code == 200
    claims = (
        await db_session.scalars(
            select(MemorySource).where(
                MemorySource.ref_id == doc["id"],
                MemorySource.source_type == "resume_claim",
            )
        )
    ).all()
    assert sorted(claim.version for claim in claims) == [2, 3]
    assert all(claim.is_superseded for claim in claims)


@pytest.mark.asyncio
async def test_switch_template_preserves_content_json(client) -> None:
    headers = await resume_auth(client)
    created = await create_resume(client, headers)

    response = await client.patch(
        f"/api/v1/resumes/{created['id']}",
        headers=headers,
        json={"template_id": "compact-tech"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["template_id"] == "compact-tech"
    assert response.json()["data"]["content_json"] == created["content_json"]
    assert (
        response.json()["data"]["content_json"]["section_order"]
        == created["content_json"]["section_order"]
    )


@pytest.mark.asyncio
async def test_duplicate_and_restore_revision(client, db_session) -> None:
    headers = await resume_auth(client)
    created = await create_resume(client, headers)
    initial_content = created["content_json"]
    changed = sample_resume()
    changed["basics"]["headline"] = "更新后的求职方向"
    edited = await client.patch(
        f"/api/v1/resumes/{created['id']}",
        headers=headers,
        json={
            "content_json": changed,
            "title": "新标题",
            "template_id": "pine-banner",
            "style_config": {"font_size_pt": 12.5},
        },
    )
    assert edited.status_code == 200

    duplicate = await client.post(f"/api/v1/resumes/{created['id']}/duplicate", headers=headers)
    assert duplicate.status_code == 201
    clone = duplicate.json()["data"]
    assert clone["id"] != created["id"]
    assert clone["content_json"] == changed
    assert clone["style_config"]["font_size_pt"] == 12.5
    assert clone["template_id"] == "pine-banner"

    history = await client.get(f"/api/v1/resumes/{created['id']}/revisions", headers=headers)
    assert history.status_code == 200
    first_revision = next(item for item in history.json()["data"] if item["version"] == 1)
    document_fields = {"content_json", "style_config", "template_id", "title"}
    assert set(first_revision["restores"]) == document_fields
    assert first_revision["content_json"] == initial_content
    assert first_revision["title"] == created["title"]
    restored = await client.post(
        f"/api/v1/resumes/{created['id']}/revisions/{first_revision['id']}/restore",
        headers=headers,
        json={"expected_version": edited.json()["data"]["version"]},
    )
    assert restored.status_code == 200
    assert restored.json()["data"]["version"] == 3
    assert restored.json()["data"]["content_json"] == initial_content
    for field in ("style_config", "template_id", "title"):
        assert restored.json()["data"][field] == created[field]
    revision_versions = (
        await db_session.scalars(
            select(ResumeRevision.version).where(ResumeRevision.resume_id == created["id"])
        )
    ).all()
    assert revision_versions == [1, 2, 3]


@pytest.mark.asyncio
async def test_restore_legacy_content_keeps_current_presentation(client, db_session) -> None:
    headers = await resume_auth(client)
    created = await create_resume(client, headers)
    path = f"/api/v1/resumes/{created['id']}"
    old = await db_session.scalar(
        select(ResumeRevision).where(ResumeRevision.resume_id == created["id"])
    )
    old.content_json = created["content_json"]
    await db_session.commit()
    saved = await client.patch(
        path,
        headers=headers,
        json={"title": "当前标题", "content_json": {}, "template_id": "pine-banner"},
    )
    assert saved.status_code == 200
    history = (await client.get(f"{path}/revisions", headers=headers)).json()["data"]
    assert history[-1]["restores"] == ["content_json"]
    restored = await client.post(
        f"{path}/revisions/{old.id}/restore",
        headers=headers,
        json={"expected_version": 2},
    )
    assert restored.status_code == 200
    result = restored.json()["data"]
    assert result["content_json"] == created["content_json"]
    assert result["title"] == "当前标题"
    assert result["template_id"] == "pine-banner"


@pytest.mark.asyncio
async def test_delete_resume_invalidates_memory_source_and_requests_recalculation(
    client, db_session, monkeypatch
) -> None:
    headers = await resume_auth(client)
    created = await create_resume(client, headers)
    resume = await db_session.get(Resume, created["id"])
    assert resume is not None
    user = await db_session.scalar(select(User).where(User.email.like("resume-%@example.com")))
    assert user is not None
    source = MemorySource(
        source_key=f"resume:{resume.id}:v1",
        user_id=user.id,
        source_type="resume",
        ref_id=resume.id,
        version=1,
        reliability=0.3,
        occurred_at=resume.created_at,
        content_text="resume evidence",
    )
    db_session.add(source)
    await db_session.commit()
    calls = []

    async def record_recalculation(db, user_id, *, background_tasks):
        calls.append((db, user_id, background_tasks))

    monkeypatch.setattr("app.api.v1.resumes.request_memory_recalculation", record_recalculation)
    response = await client.delete(f"/api/v1/resumes/{created['id']}", headers=headers)

    assert response.status_code == 200
    await db_session.refresh(source)
    assert source.is_superseded is True
    assert (
        await db_session.scalar(
            select(MemorySource).where(
                MemorySource.ref_id == resume.id, MemorySource.is_superseded.is_(False)
            )
        )
        is None
    )
    assert len(calls) == 1 and calls[0][1] == user.id
    assert calls[0][2] is not None


@pytest.mark.asyncio
async def test_print_route_signature_verification() -> None:
    from app.providers.pdf_renderer import generate_print_signature, verify_print_signature

    resume_id = "94f17e45-e12e-4c31-9650-32491174bf13"
    now = 1_800_000_000
    token = generate_print_signature(resume_id, now=now)

    assert verify_print_signature(resume_id, token, now=now + 1)
    assert not verify_print_signature(resume_id, token, now=now + 61)
    assert not verify_print_signature("f584ad2f-fb3e-4dd2-a7ea-af5fc85870a3", token, now=now + 1)


def test_smart_one_page_compression_steps() -> None:
    from app.providers.pdf_renderer import compute_compression_plan

    assert compute_compression_plan(1080).pages == 1
    assert compute_compression_plan(1080).steps == ()
    assert compute_compression_plan(1240).pages == 1
    assert len(compute_compression_plan(1240).steps) > 0
    assert compute_compression_plan(2100).pages == 2


@pytest.mark.asyncio
async def test_pdf_export_returns_valid_pdf_bytes(client, monkeypatch) -> None:
    headers = await resume_auth(client)
    created = await create_resume(client, headers)

    async def fake_render_resume_pdf(*args, **kwargs):
        return b"%PDF-1.7\nmock resume pdf"

    monkeypatch.setattr("app.api.v1.resumes.render_resume_pdf", fake_render_resume_pdf)
    response = await client.post(f"/api/v1/resumes/{created['id']}/export-pdf", headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.headers["x-resume-pages"] == "1"
    assert response.content.startswith(b"%PDF-")


@pytest.mark.asyncio
async def test_print_route_requires_a_resume_bound_signature(client) -> None:
    from app.providers.pdf_renderer import generate_print_signature

    headers = await resume_auth(client)
    created = await create_resume(client, headers)
    resume_id = created["id"]

    missing = await client.get(f"/api/v1/resumes/{resume_id}/print")
    assert missing.status_code == 403
    valid_token = generate_print_signature(resume_id)
    valid = await client.get(f"/api/v1/resumes/{resume_id}/print", params={"token": valid_token})
    assert valid.status_code == 200
    assert valid.json()["data"]["id"] == resume_id
    assert valid.headers["cache-control"] == "no-store"
    swapped_token = generate_print_signature("f584ad2f-fb3e-4dd2-a7ea-af5fc85870a3")
    swapped = await client.get(
        f"/api/v1/resumes/{resume_id}/print", params={"token": swapped_token}
    )
    assert swapped.status_code == 403


@pytest.mark.asyncio
async def test_resume_mutation_and_history_routes_are_owner_scoped(client) -> None:
    owner_headers = await resume_auth(client)
    created = await create_resume(client, owner_headers)
    other_headers = await resume_auth(client)
    resume_id = created["id"]

    own_list = await client.get("/api/v1/resumes", headers=other_headers)
    assert own_list.status_code == 200
    assert own_list.json()["data"] == []
    assert (
        await client.get(f"/api/v1/resumes/{resume_id}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/resumes/{resume_id}", headers=other_headers, json={"title": "越权修改"}
        )
    ).status_code == 404
    assert (
        await client.post(f"/api/v1/resumes/{resume_id}/duplicate", headers=other_headers)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/resumes/{resume_id}/revisions", headers=other_headers)
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/resumes/{resume_id}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.post(f"/api/v1/resumes/{resume_id}/export-pdf", headers=other_headers)
    ).status_code == 404
