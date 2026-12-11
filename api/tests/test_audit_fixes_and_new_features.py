from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.applications import ApplicationMoveBody
from app.api.v1.resumes import _normalized_style_config
from app.api.v1.settings import SpeechConfigBody, _normalize_base_url
from app.core.responses import APIError
from app.models import MemorySource
from app.providers.llm import OpenAICompatibleProvider, _strip_json_fences
from app.schemas.library import LibraryDocumentResponse
from app.services.memory_engine.inferencer import InferenceObservation, infer_all


def test_strip_json_fences_and_deepseek_reasoning_effort() -> None:
    assert _strip_json_fences('```json\n{"ok": true}\n```') == '{"ok": true}'
    assert _strip_json_fences('Prefix text {"ok": 1} trailing') == '{"ok": 1}'

    provider = OpenAICompatibleProvider(
        base_url="https://api.deepseek.com/v1",
        api_key="test-key",
        default_model="deepseek-flash",
    )
    payload = provider._payload(
        [{"role": "user", "content": "hi"}],
        model=None,
        temperature=0.1,
        structured=True,
    )
    assert payload["reasoning_effort"] == "low"
    assert payload["response_format"] == {"type": "json_object"}


def test_legacy_style_config_and_library_folder_normalization() -> None:
    normalized = _normalized_style_config({"density": "comfortable"})
    assert normalized["font_size_pt"] == 10.0
    assert normalized["line_height"] == 1.42
    assert normalized["page_margin_mm"] == 14
    assert normalized["smart_one_page"] is True

    now = datetime.now(UTC)
    doc = LibraryDocumentResponse.model_validate(
        {
            "id": uuid4(),
            "folder": "project_notes",
            "title": "复盘",
            "file_type": "text/markdown",
            "file_size_bytes": 120,
            "parse_status": "completed",
            "chunk_count": 2,
            "created_at": now,
            "updated_at": now,
        }
    )
    assert doc.folder == "project"


def test_inferencer_clamps_sibling_mu_within_bounds() -> None:
    now = datetime.now(UTC)
    observations = [
        InferenceObservation(
            id=f"obs-{i}",
            topic_key="redis.persistence",
            observed_at=now - timedelta(days=30 - i),
            source_type="real_interview",
            reliability=1.0,
            score_normalized=1.0,
            difficulty_level=3,
        )
        for i in range(30)
    ]
    states = infer_all(observations, as_of=now)
    for topic_state in states.values():
        assert -4.0 <= topic_state.mu <= 4.0


async def _register_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"audit_{uuid4().hex[:8]}@lockoffer.ai",
            "password": "StrongPassword123!",
            "name": "审计测试用户",
            "target_role": "backend",
        },
    )
    assert response.status_code == 201
    token = response.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_settings_ai_status_and_ping(client: AsyncClient) -> None:
    headers = await _register_headers(client)
    status_resp = await client.get("/api/v1/settings/ai-status", headers=headers)
    assert status_resp.status_code == 200
    data = status_resp.json()["data"]
    assert "llm_provider" in data
    assert "llm_api_key" not in data

    ping_resp = await client.post("/api/v1/settings/ai-ping", headers=headers)
    assert ping_resp.status_code == 200
    assert ping_resp.json()["data"]["ok"] is True


def test_application_move_accepts_archived_stage() -> None:
    body = ApplicationMoveBody(target_stage="archived", target_order=0)

    assert body.target_stage == "archived"


def test_custom_model_base_url_rejects_credentials_and_malformed_urls() -> None:
    for url in ("https://user:password@example.com/v1", "http://[::1"):
        with pytest.raises(APIError):
            _normalize_base_url(url)


def test_custom_model_and_speech_urls_allow_local_providers() -> None:
    assert _normalize_base_url("http://localhost:11434/v1") == "http://localhost:11434/v1"
    assert _normalize_base_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1"
    config = SpeechConfigBody(local_asr_url="http://host.docker.internal:8001/v1")

    assert config.local_asr_url == "http://host.docker.internal:8001/v1"


@pytest.mark.asyncio
async def test_profile_patch_accepts_null_preferences(client: AsyncClient) -> None:
    headers = await _register_headers(client)

    response = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"preferences": None},
    )

    assert response.status_code == 200
    assert response.json()["data"]["preferences"] == {}


@pytest.mark.asyncio
async def test_ai_ping_does_not_return_upstream_exception_details(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = await _register_headers(client)
    sentinel = "sensitive-provider-api-key-123"

    class FailingProvider:
        async def complete(self, *args, **kwargs):
            raise RuntimeError(f"authorization failed: {sentinel}")

    monkeypatch.setattr(
        "app.api.v1.settings.resolve_user_llm",
        lambda *args, **kwargs: SimpleNamespace(
            provider=FailingProvider(),
            model_fast="test-model",
            provider_kind="openai_compatible",
        ),
    )

    response = await client.post("/api/v1/settings/ai-ping", headers=headers)

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["ok"] is False
    assert sentinel not in response.text


@pytest.mark.asyncio
async def test_offers_crud_ranking_compare_and_pref_isolation(client: AsyncClient) -> None:
    headers = await _register_headers(client)

    offer_a = await client.post(
        "/api/v1/offers",
        headers=headers,
        json={
            "company": "字节跳动",
            "role": "后端研发",
            "city": "上海",
            "base_monthly_k": 30,
            "months": 15,
            "sign_on_k": 30,
            "equity_annual_k": 80,
            "growth_score": 92,
            "wlb_score": 65,
            "team_score": 85,
            "brand_score": 95,
        },
    )
    assert offer_a.status_code == 201
    assert offer_a.json()["data"]["first_year_total_k"] == 560.0

    offer_b = await client.post(
        "/api/v1/offers",
        headers=headers,
        json={
            "company": "蚂蚁集团",
            "role": "AI Agent 研发",
            "city": "杭州",
            "base_monthly_k": 26,
            "months": 16,
            "sign_on_k": 20,
            "equity_annual_k": 60,
            "growth_score": 88,
            "wlb_score": 82,
            "team_score": 86,
            "brand_score": 90,
        },
    )
    assert offer_b.status_code == 201

    # Patching profile preferences must not wipe private offers
    patch_me = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"preferences": {"theme": "atelier"}},
    )
    assert patch_me.status_code == 200
    assert "__lockoffer_offers" not in patch_me.json()["data"]["preferences"]

    listed = await client.get("/api/v1/offers", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["data"]["items"]) == 2

    compare = await client.post(
        "/api/v1/offers/compare-ai",
        headers=headers,
        json={"weights": {"compensation": 40, "growth": 25, "wlb": 15, "team": 10, "brand": 10}},
    )
    assert compare.status_code == 200
    advice = compare.json()["data"]
    assert advice["recommended_company"]
    assert len(advice["negotiation_tips"]) >= 1

    deleted = await client.delete(
        f"/api/v1/offers/{offer_b.json()['data']['id']}", headers=headers
    )
    assert deleted.status_code == 200


@pytest.mark.asyncio
async def test_resume_pitch_and_resume_claim_memory_sync(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    headers = await _register_headers(client)
    created = await client.post(
        "/api/v1/resumes",
        headers=headers,
        json={
            "title": "后端主简历",
            "content_json": {
                "basics": {"name": "林知远", "headline": "后端研发工程师"},
                "projects": [
                    {
                        "id": "p1",
                        "name": "高并发订单履约系统",
                        "role": "核心开发",
                        "tech_stack": ["Go", "Redis", "Kafka"],
                        "bullets": [{"id": "b1", "text": "使用 Kafka 幂等键防止订单重复消费。"}],
                    }
                ],
            },
        },
    )
    assert created.status_code == 201
    resume_id = created.json()["data"]["id"]

    # Patch content and confirm a resume_claim MemorySource is created
    patched = await client.patch(
        f"/api/v1/resumes/{resume_id}",
        headers=headers,
        json={
            "content_json": {
                "basics": {"name": "林知远", "headline": "后端研发工程师"},
                "projects": [
                    {
                        "id": "p1",
                        "name": "高并发订单履约系统",
                        "role": "核心开发",
                        "tech_stack": ["Go", "Redis", "Kafka"],
                        "bullets": [
                            {"id": "b1", "text": "使用 Redis 分布式锁和 Kafka 幂等键防重。"}
                        ],
                    }
                ],
            }
        },
    )
    assert patched.status_code == 200
    sources = list(
        (
            await db_session.scalars(
                select(MemorySource).where(
                    MemorySource.source_type == "resume_claim",
                    MemorySource.is_superseded.is_(False),
                )
            )
        ).all()
    )
    assert len(sources) == 1
    assert "Redis 分布式锁" in sources[0].content_text

    # Generate AI pitch & cover letter
    pitch = await client.post(
        f"/api/v1/resumes/{resume_id}/pitch",
        headers=headers,
        json={"style": "technical"},
    )
    assert pitch.status_code == 200
    pitch_data = pitch.json()["data"]
    assert "林知远" in pitch_data["elevator_pitch_30s"]
    assert len(pitch_data["interview_intro_2m"]) >= 40
    assert len(pitch_data["cover_letter"]) >= 40
