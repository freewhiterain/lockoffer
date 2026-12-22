"""Exercise real dependency selection with local model doubles only."""

from uuid import uuid4

import pytest

from app.api.v1 import resume_ai
from app.providers.llm import ResolvedLLM, StructuredOutputError

LINE = "为订单服务配置 Redis 持久化。"
PATH = "/projects/0/bullets/0/text"
JD = "任职要求：熟悉 Redis 持久化与恢复流程；具备 Kubernetes 生产集群排障经验。办公地点杭州。"


@pytest.fixture
async def resume(client):
    result = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"diagnostics-{uuid4().hex}@example.org",
            "name": "测试",
            "password": "ValidPassword123",
        },
    )
    assert result.status_code == 201
    headers = {"Authorization": "Bearer " + result.json()["data"]["access_token"]}
    project = {"id": "p1", "bullets": [{"id": "b1", "text": LINE}]}
    created = await client.post(
        "/api/v1/resumes",
        headers=headers,
        json={"title": "我的简历", "content_json": {"projects": [project]}},
    )
    assert created.status_code == 201
    return headers, "/api/v1/resumes/" + created.json()["data"]["id"]


async def test_demo_diagnosis_requires_a_valid_path_and_preserves_the_quote(client, resume):
    headers, path = resume
    body = {"mode": "rewrite_bullet", "section_path": PATH}
    review = await client.post(path + "/ai-review", headers=headers, json=body)
    assert review.status_code == 200, review.text
    data = review.json()["data"]
    assert "演示" in data["summary_note"]
    (item,) = data["suggestions"]
    assert item["status"] == "pending"
    assert item["original_text"] == item["evidence_source"]["quote"] == LINE
    assert item["section_path"] == item["evidence_source"]["section_path"] == PATH
    assert "[请核实补充：具体指标]" in item["suggested_text"]
    invalid = await client.post(
        path + "/ai-review", headers=headers, json={**body, "section_path": "/basics/name"}
    )
    assert invalid.status_code == 400
    assert (await client.get(path, headers=headers)).json()["data"]["version"] == 1


async def test_default_jd_comparison_uses_inline_requirements(client, resume):
    headers, path = resume
    response = await client.post(path + "/jd-match", headers=headers, json={"raw_jd_text": JD})
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert "演示" in result["summary_note"]
    (hit,) = result["matched"]
    assert hit["resume_evidence"] == LINE
    assert hit["section_path"] == PATH
    assert hit["jd_requirement"] == "熟悉 Redis 持久化与恢复流程"
    assert [item["topic_key"] for item in result["real_gaps"]] == ["devops.k8s"]


@pytest.mark.parametrize(
    ("global_strong", "custom_strong"),
    [
        ("default-strong", "strong-local"),
        ("default-local", "strong-local"),
        ("default-local", "default-local"),
    ],
)
async def test_custom_profile_retains_model_mapping_and_reports_provider_failure(
    client, resume, monkeypatch, global_strong, custom_strong
):
    headers, path = resume
    calls = []

    class Provider:
        async def complete_structured(self, messages, *, response_model, model, **kwargs):
            calls.append(model)
            if response_model.__name__ == "ResumeAiReviewOutput":
                raise StructuredOutputError("private provider failure details")
            return response_model.model_validate(
                {
                    "elevator_pitch_30s": "简历自我介绍" * 5,
                    "interview_intro_2m": "详细的自我介绍" * 10,
                    "cover_letter": "我的求职信" * 10,
                    "key_highlights": ["经验", "成果"],
                }
            )

    custom = ResolvedLLM(
        provider=Provider(),
        model_fast="fast-local",
        model_strong=custom_strong,
        profile_id="custom",
        profile_name="custom",
        provider_kind="openai_compatible",
        base_url_host="test.invalid",
    )
    monkeypatch.setattr(resume_ai, "resolve_user_llm", lambda *args: custom)
    monkeypatch.setattr(resume_ai.get_settings(), "llm_model_fast", "default-local")
    monkeypatch.setattr(resume_ai.get_settings(), "llm_model_strong", global_strong)
    review = await client.post(path + "/ai-review", headers=headers, json={})
    assert review.status_code == 502
    assert "private provider" not in review.text
    pitch = await client.post(path + "/pitch", headers=headers, json={})
    assert pitch.status_code == 200
    assert pitch.json()["data"]["used_fallback"] is False
    assert calls == ["fast-local", custom_strong]
