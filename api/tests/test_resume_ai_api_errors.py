import asyncio
import json
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select, update

from app.api.v1 import resume_ai
from app.main import app
from app.models import (
    AsyncJob,
    JobDescription,
    LibraryChunk,
    LibraryDocument,
    MemorySource,
    Resume,
    ResumeAiSuggestion,
    ResumeRevision,
)
from app.providers.llm import OpenAICompatibleProvider
from app.services.resume_ai import review

RESUMES = "/api/v1/resumes"
LINE = "为订单系统实现 Redis 缓存。"
PATH = "/projects/0/bullets/0/text"
MISSING = "/projects/0/bullets/1/text"
JD = "负责订单系统后端开发，需要掌握 Redis 持久化、MySQL 索引与慢查询优化。"


@pytest.fixture
async def resume(client):
    registration = await client.post(
        "/api/v1/auth/register",
        json={"name": "求职者", "email": "resume@example.com", "password": "ValidPass123"},
    )
    assert registration.status_code == 201
    client.headers["Authorization"] = "Bearer " + registration.json()["data"]["access_token"]
    project = {"id": "p1", "bullets": [{"id": "b1", "text": LINE}]}
    created = await client.post(RESUMES, json={"content_json": {"projects": [project]}})
    assert created.status_code == 201
    return created.json()["data"]


@pytest.fixture
async def job_id(resume, db_session):
    job = JobDescription(
        user_id=UUID(resume["user_id"]),
        company="示例",
        title="后端开发",
        role_category="backend",
        raw_text=JD,
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.commit()
    return str(job.id)


@pytest.fixture
def provider(monkeypatch):
    llm = AsyncMock()
    llm.complete_structured.side_effect = TimeoutError("private provider failure")
    monkeypatch.setitem(app.dependency_overrides, resume_ai.get_resume_ai_llm, lambda: llm)
    return llm.complete_structured


def _error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code and body["request_id"] and body["message"]
    assert "private provider failure" not in response.text


async def _unchanged(db, resume, suggestions=()):
    rows = await db.execute(select(Resume.id, Resume.version, Resume.content_json))
    assert rows.all() == [(UUID(resume["id"]), 1, resume["content_json"])]
    assert (await db.scalars(select(ResumeRevision.version))).all() == [1]
    fields = (ResumeAiSuggestion.id, ResumeAiSuggestion.status, ResumeAiSuggestion.suggestion_type)
    assert (await db.execute(select(*fields))).all() == list(suggestions)
    [claim] = (await db.scalars(select(MemorySource))).all()
    assert claim.ref_id == UUID(resume["id"]) and claim.source_type == "resume_claim"
    assert claim.version == 1 and not claim.is_superseded and claim.content_text == LINE
    [job] = (await db.scalars(select(AsyncJob))).all()
    assert job.job_type == "memory_recompute" and job.user_id == claim.user_id


@pytest.mark.parametrize(
    "overrides,edit,status,code",
    [
        ({"section_path": MISSING}, {}, 409, 40901),
        ({"original_text": "已改写的旧原文"}, {}, 409, 40901),
        ({"suggested_text": None}, {}, 409, 40901),
        ({"suggested_text": "  "}, {}, 409, 40901),
        ({}, {"edited_text": "   "}, 400, 40001),
        ({"suggested_text": "字" * 1597 + "90%"}, {}, 422, 42201),
        ({"suggested_text": "字" * 1601}, {}, 400, 40001),
        ({"suggested_text": "实现订单缓存（[请核实补充：具体指标]）"}, {}, 422, 42201),
        (
            {"suggested_text": "实现订单缓存，覆盖[请核实补充：具体故障场景/恢复验证项]。"},
            {},
            422,
            42201,
        ),
        ({}, {"edited_text": "实现订单缓存（【待核实】）"}, 422, 42201),
        ({}, {"edited_text": "实现订单缓存，QPS 提升 45%。"}, 422, 42201),
    ],
    ids=[
        "removed",
        "stale",
        "no-rewrite",
        "blank-rewrite",
        "blank-edit",
        "unsupported-metric-at-length-limit",
        "too-long",
        "unresolved-metric",
        "unresolved-context",
        "unresolved-edit",
        "fabricated-edit",
    ],
)
async def test_unusable_suggestion_remains_pending(
    client, db_session, resume, overrides, edit, status, code
):
    draft = {"section_path": PATH, "original_text": LINE, "suggested_text": "实现订单缓存。"}
    draft.update(overrides)
    item = ResumeAiSuggestion(
        resume_id=UUID(resume["id"]),
        suggestion_type="rewrite",
        reason="精简",
        evidence_source={"quote": LINE},
        **draft,
    )
    db_session.add(item)
    await db_session.commit()
    path = f"{RESUMES}/{resume['id']}/suggestions/{item.id}/decide"
    response = await client.post(path, json={"action": "accept", **edit})
    _error(response, status, code)
    if status == 422:
        [issue] = response.json()["data"]["issues"]
        assert issue["path"] == PATH and issue["label"] and issue["message"]
        assert LINE not in response.text
    await _unchanged(db_session, resume, [(item.id, "pending", "rewrite")])
    assert item.suggested_text == draft["suggested_text"]


async def test_jd_clarification_stays_pending_until_edited(client, db_session, resume):
    draft = "实现订单缓存，覆盖[请核实补充：具体故障场景/恢复验证项]。"
    item = ResumeAiSuggestion(
        resume_id=UUID(resume["id"]),
        section_path=PATH,
        suggestion_type="jd_match",
        original_text=LINE,
        suggested_text=draft,
        reason="补充实际场景",
        evidence_source={"type": "resume", "quote": LINE},
    )
    db_session.add(item)
    await db_session.commit()
    path = f"{RESUMES}/{resume['id']}/suggestions/{item.id}/decide"
    for body in ({"action": "accept"}, {"action": "accept", "edited_text": draft}):
        _error(await client.post(path, json=body), 422, 42201)
        await _unchanged(db_session, resume, [(item.id, "pending", "jd_match")])
    clean = "使用 Redis 为订单系统实现缓存。"
    applied = await client.post(path, json={"action": "accept", "edited_text": clean})
    assert applied.status_code == 200
    saved = applied.json()["data"]["resume"]
    assert (
        saved["version"] == 2
        and saved["content_json"]["projects"][0]["bullets"][0]["text"] == clean
    )
    assert "请核实补充" not in applied.text
    assert not await db_session.scalar(
        select(MemorySource.id).where(MemorySource.content_text.contains("请核实补充"))
    )


async def test_rejected_suggestion_cannot_be_accepted_later(client, db_session, resume):
    root = f"{RESUMES}/{resume['id']}"
    review = await client.post(f"{root}/ai-review", json={})
    assert review.status_code == 200
    item = review.json()["data"]["suggestions"][0]
    path = f"{root}/suggestions/{item['id']}/decide"
    assert (await client.post(path, json={"action": "reject"})).status_code == 200
    _error(await client.post(path, json={"action": "accept"}), 409, 40901)
    await _unchanged(db_session, resume, [(UUID(item["id"]), "rejected", item["suggestion_type"])])


async def test_missing_inputs_do_not_call_model_or_create_records(
    client, db_session, resume, job_id, provider
):
    root = f"{RESUMES}/{resume['id']}"
    cases = [
        (f"suggestions/{uuid4()}/decide", {"action": "accept"}, 404, 40401),
        ("ai-review", {"mode": "rewrite_bullet", "section_path": MISSING}, 400, 40001),
        ("ai-review", {"ref_doc_ids": [str(uuid4())]}, 404, 40401),
        ("jd-match", {}, 400, 40001),
        ("jd-match", {"job_id": job_id, "raw_jd_text": JD}, 400, 40001),
        ("jd-match", {"job_id": str(uuid4())}, 404, 40401),
        ("pitch", {"job_id": str(uuid4())}, 404, 40401),
    ]
    for route, body, status, code in cases:
        _error(await client.post(f"{root}/{route}", json=body), status, code)
    provider.assert_not_awaited()
    await _unchanged(db_session, resume)


async def test_invalid_jd_gap_never_enters_memory(client, db_session, resume, job_id):
    path = f"{RESUMES}/{resume['id']}/jd-match/prepare"
    for topic, requirement in (("unknown", "Redis 持久化"), ("devops.k8s", "Kubernetes 运维")):
        body = {"job_id": job_id, "topic_key": topic, "jd_requirement": requirement}
        _error(await client.post(path, json=body), 400, 40001)
    await _unchanged(db_session, resume)


@pytest.mark.parametrize("route", ["jd-match", "create-tailored-copy", "pitch"])
async def test_model_outage_creates_no_copy_or_suggestion(
    client, resume, job_id, db_session, provider, route
):
    response = await client.post(f"{RESUMES}/{resume['id']}/{route}", json={"job_id": job_id})
    provider.assert_awaited_once()
    if route == "pitch":
        assert response.status_code == 200
        assert response.json()["data"]["used_fallback"] is True
        assert "private provider failure" not in response.text
    else:
        _error(response, 502, 50201)
    await _unchanged(db_session, resume)


@pytest.fixture
async def review_upstream(monkeypatch):
    send = AsyncMock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as http:
        llm = OpenAICompatibleProvider(
            base_url="https://example.invalid", api_key="", default_model="fast", http_client=http
        )
        monkeypatch.setitem(app.dependency_overrides, resume_ai.get_resume_ai_llm, lambda: llm)
        yield send


def _review_response(suggestion=None):
    text = "private provider failure"
    if suggestion:
        draft = {
            "section_path": PATH,
            "original_text": LINE,
            "suggested_text": suggestion,
            "evidence_quote": LINE,
            "suggestion_type": "rewrite",
            "reason": "润色",
        }
        text = json.dumps({"suggestions": [draft]})
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.mark.parametrize("invalid_first, expected", [(0, 2), (1, 3), (2, 2)])
async def test_review_format_and_fact_repairs_do_not_multiply(
    client, db_session, resume, review_upstream, invalid_first, expected
):
    review_upstream.side_effect = [
        *[_review_response() for _ in range(invalid_first)],
        _review_response("优化缓存，提升 45%。"),
        *[_review_response() for _ in range(3)],
    ]
    response = await client.post(f"{RESUMES}/{resume['id']}/ai-review", json={})
    _error(response, 502, 50201)
    assert review_upstream.await_count == expected
    await _unchanged(db_session, resume)


async def test_third_review_attempt_can_still_repair_an_unverified_claim(
    client, resume, review_upstream
):
    clean = "使用 Redis 为订单系统实现缓存。"
    review_upstream.side_effect = [
        _review_response(),
        _review_response("优化缓存，提升 45%。"),
        _review_response(clean),
    ]
    response = await client.post(f"{RESUMES}/{resume['id']}/ai-review", json={})
    assert response.status_code == 200
    [item] = response.json()["data"]["suggestions"]
    assert item["suggested_text"] == clean
    assert review_upstream.await_count == 3


@pytest.mark.parametrize("cancel", [False, True])
async def test_review_correction_shares_initial_deadline_and_respects_cancellation(
    client, db_session, resume, monkeypatch, review_upstream, cancel
):
    # Expire the original scope on demand so the test doesn't depend on clock resolution.
    deadline = asyncio.timeout(60)
    monkeypatch.setattr(review, "timeout", lambda seconds: deadline)

    async def serve(request):
        if review_upstream.await_count == 1:
            return _review_response("优化缓存，提升 45%。")
        if cancel:
            asyncio.current_task().cancel()
        else:
            deadline.reschedule(0)
        await asyncio.Event().wait()

    review_upstream.side_effect = serve
    async with asyncio.timeout(5):
        task = asyncio.create_task(client.post(f"{RESUMES}/{resume['id']}/ai-review", json={}))
        if cancel:
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            _error(await task, 502, 50201)
            assert deadline.expired()
    assert review_upstream.await_count == 2
    await _unchanged(db_session, resume)


async def test_tailored_copy_rechecks_original_after_analysis(
    client, resume, job_id, db_session, monkeypatch
):
    analyze = resume_ai.analyze_jd_match
    original_id = UUID(resume["id"])

    async def edit_during_analysis(*args, **kwargs):
        result = await analyze(*args, **kwargs)
        # Simulate a second editor committing after the API read the original.
        await db_session.execute(
            update(Resume)
            .where(Resume.id == original_id)
            .values(version=2, title="新标题")
            .execution_options(synchronize_session=False)
        )
        return result

    monkeypatch.setattr(resume_ai, "analyze_jd_match", edit_during_analysis)
    path = f"{RESUMES}/{original_id}/create-tailored-copy"
    response = await client.post(path, json={"job_id": job_id})
    _error(response, 409, 40902)
    assert response.json()["data"] == {"expected_version": 1, "current_version": 2}
    assert (await db_session.scalars(select(Resume.id))).all() == [original_id]
    assert (await db_session.scalars(select(MemorySource.ref_id))).all() == [original_id]
    assert await db_session.scalar(select(ResumeAiSuggestion.id)) is None


async def test_failed_structuring_creates_no_import_or_revision(
    client, resume, db_session, monkeypatch
):
    extract = AsyncMock(side_effect=TimeoutError("private provider failure"))
    monkeypatch.setattr(resume_ai, "extract_resume_content", extract)
    files = {"file": ("profile.md", LINE.encode(), "text/markdown")}
    _error(await client.post(f"{RESUMES}/import", files=files), 502, 50201)
    extract.assert_awaited_once()
    await _unchanged(db_session, resume)


async def _import_for_job(client, job_id):
    return await client.post(
        f"{RESUMES}/import",
        files={"file": ("profile.md", LINE.encode(), "text/markdown")},
        data={"target_job_id": job_id},
    )


async def test_import_retains_target_job(client, job_id, monkeypatch):
    extract = AsyncMock(return_value=resume_ai.ResumeContent())
    monkeypatch.setattr(resume_ai, "extract_resume_content", extract)
    response = await _import_for_job(client, job_id)
    assert response.status_code == 201, response.text
    imported = response.json()["data"]
    assert imported["target_job_id"] == job_id
    listed = (await client.get(RESUMES)).json()["data"]
    saved = next(row for row in listed if row["id"] == imported["id"])
    assert saved["target_job"]["id"] == job_id
    extract.assert_awaited_once()


async def test_import_denies_foreign_job_before_extraction(
    client, resume, job_id, db_session, monkeypatch
):
    extract = AsyncMock(return_value=resume_ai.ResumeContent())
    monkeypatch.setattr(resume_ai, "extract_resume_content", extract)
    other = await client.post(
        "/api/v1/auth/register",
        json={"name": "他人", "email": "other@example.com", "password": "ValidPass123"},
    )
    client.headers["Authorization"] = "Bearer " + other.json()["data"]["access_token"]
    for key in (job_id, str(uuid4())):
        _error(await _import_for_job(client, key), 404, 40401)
    extract.assert_not_awaited()
    await _unchanged(db_session, resume)


async def test_import_rechecks_job_after_extraction(
    client, resume, job_id, db_session, monkeypatch
):
    async def remove_job(_):
        job = await db_session.get(JobDescription, UUID(job_id))
        await db_session.delete(job)
        await db_session.commit()
        return resume_ai.ResumeContent()

    monkeypatch.setattr(resume_ai, "extract_resume_content", remove_job)
    _error(await _import_for_job(client, job_id), 404, 40401)
    await _unchanged(db_session, resume)


@pytest.fixture
async def reference(resume, db_session):
    user_id = UUID(resume["user_id"])
    doc = LibraryDocument(
        user_id=user_id,
        folder="other",
        title="压测记录",
        file_type="txt",
        file_url="local",
        file_size_bytes=100,
        parse_status="indexed",
        chunk_count=1,
    )
    db_session.add(doc)
    await db_session.flush()
    chunk = LibraryChunk(
        user_id=user_id,
        document_id=doc.id,
        chunk_index=0,
        content="订单缓存使吞吐量提升 45%。",
        embedding=[0.0] * 1024,
        tsv=func.to_tsvector("simple", "test"),
    )
    db_session.add(chunk)
    await db_session.commit()
    return doc, chunk


@pytest.mark.parametrize("change", ["resume", "deleted", "rewritten", "reindex"])
async def test_review_discards_stale_inference(
    client, db_session, resume, provider, reference, change
):
    doc, chunk = reference
    evidence = chunk.content

    async def complete(messages, *, response_model, **kwargs):
        if change == "resume":
            await db_session.execute(update(Resume).values(version=2))
        elif change == "deleted":
            await db_session.delete(doc)
        elif change == "rewritten":
            chunk.content = "暂未压测。"
        else:
            doc.parse_status = "pending"
        await db_session.commit()
        return response_model.model_validate(
            {
                "summary_note": "已核实指标",
                "suggestions": [
                    {
                        "section_path": PATH,
                        "suggestion_type": "rewrite",
                        "original_text": LINE,
                        "suggested_text": evidence,
                        "reason": "补充压测指标",
                        "evidence_quote": evidence,
                    }
                ],
            }
        )

    provider.side_effect = complete
    response = await client.post(
        f"{RESUMES}/{resume['id']}/ai-review", json={"ref_doc_ids": [str(doc.id)]}
    )
    _error(response, 409, 40901)
    provider.assert_awaited_once()
    assert await db_session.scalar(select(ResumeAiSuggestion.id)) is None
    assert await db_session.scalar(select(Resume.version)) == (2 if change == "resume" else 1)


@pytest.mark.parametrize("case", ["valid", "missing", "mismatch", "invalid", "unowned", "changed"])
async def test_accept_rechecks_library_quote_but_reject_does_not(
    client, db_session, resume, reference, case
):
    doc, chunk = reference
    source = {
        "type": "library",
        "quote": chunk.content,
        "document_id": str(doc.id),
        "chunk_id": str(chunk.id),
    }
    draft = ResumeAiSuggestion(
        resume_id=UUID(resume["id"]),
        section_path=PATH,
        suggestion_type="rewrite",
        original_text=LINE,
        suggested_text=chunk.content,
        reason="补充指标",
        evidence_source=source,
    )
    if case == "missing":
        await db_session.delete(doc)
    elif case == "mismatch":
        source["chunk_id"] = str(uuid4())
    elif case == "invalid":
        source.pop("document_id")
    elif case == "unowned":
        doc.user_id = None
    elif case == "changed":
        chunk.content = "尚未压测。"
    db_session.add(draft)
    await db_session.commit()
    path = f"{RESUMES}/{resume['id']}/suggestions/{draft.id}/decide"
    response = await client.post(path, json={"action": "accept"})
    if case == "valid":
        assert response.status_code == 200
        assert response.json()["data"]["resume"]["version"] == 2
        return
    _error(response, 409, 40901)
    await _unchanged(db_session, resume, [(draft.id, "pending", "rewrite")])
    rejected = await client.post(path, json={"action": "reject"})
    assert rejected.status_code == 200
    await _unchanged(db_session, resume, [(draft.id, "rejected", "rewrite")])


@pytest.mark.parametrize("case", ["valid", "edited_report", "expired", "job", "resume"])
async def test_copy_reuses_only_verified_current_match(
    client, resume, job_id, db_session, provider, case, monkeypatch
):
    from app.services.resume_ai import copy_proof

    def complete(messages, *, response_model, **kwargs):
        return response_model.model_validate(
            {
                "decisions": [
                    {
                        "requirement_id": 1,
                        "status": "needs_clarification",
                        "evidence_id": 1,
                        "quote": LINE,
                        "reason": "需核实范围",
                        "suggested_rewrite": "实现订单系统 Redis 缓存。",
                    }
                ]
            }
        )

    provider.side_effect = complete
    path = f"{RESUMES}/{resume['id']}"
    review = await client.post(path + "/jd-match", json={"job_id": job_id})
    assert review.status_code == 200
    report = review.json()["data"]
    assert report["copy_proof"]
    if case == "edited_report":
        report["summary_note"] = "修改内容"
    elif case == "expired":
        later = copy_proof.time() + 901
        monkeypatch.setattr(copy_proof, "time", lambda: later)
    elif case == "job":
        await db_session.execute(update(JobDescription).values(raw_text=JD + "要求发生变化"))
    elif case == "resume":
        await db_session.execute(update(Resume).values(version=2))
    await db_session.commit()
    response = await client.post(
        path + "/create-tailored-copy", json={"job_id": job_id, "previous_match": report}
    )
    provider.assert_awaited_once()
    if case != "valid":
        _error(response, 409, 40901)
        assert (await db_session.scalars(select(Resume.id))).all() == [UUID(resume["id"])]
        return
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    assert result["resume"]["id"] != resume["id"]
    assert result["jd_match"]["summary_note"] == report["summary_note"]
    assert "copy_proof" not in result["jd_match"]
    [original] = report["needs_clarification"]
    [copy] = result["jd_match"]["needs_clarification"]
    assert original["suggestion_id"] and copy["suggestion_id"] != original["suggestion_id"]
    assert copy["suggested_rewrite"] == original["suggested_rewrite"]


@pytest.mark.parametrize("action", ["jd-match", "create-tailored-copy"])
async def test_changed_job_during_analysis_leaves_no_writes(
    client, resume, job_id, db_session, provider, action
):
    async def edit_job(messages, *, response_model, **kwargs):
        await db_session.execute(update(JobDescription).values(raw_text=JD + "已经调整"))
        return response_model.model_validate({"decisions": []})

    provider.side_effect = edit_job
    path = f"{RESUMES}/{resume['id']}/{action}"
    response = await client.post(path, json={"job_id": job_id})
    _error(response, 409, 40901)
    provider.assert_awaited_once()
    await _unchanged(db_session, resume)


@pytest.mark.parametrize("problem", ["吞吐量提升 45%。", "我不会虚构经验。", "我应聘目标岗位。"])
async def test_pitch_replaces_unsupported_claims_or_editorial_asides(
    client, resume, provider, problem
):
    def complete(messages, *, response_model, **kwargs):
        return response_model.model_validate(
            {
                "elevator_pitch_30s": LINE * 2,
                "interview_intro_2m": LINE * 4,
                "cover_letter": LINE * 4 + problem,
                "key_highlights": ["订单服务", "Redis 缓存"],
            }
        )

    provider.side_effect = complete
    response = await client.post(f"{RESUMES}/{resume['id']}/pitch", json={"raw_jd_text": JD})
    assert response.status_code == 200
    assert response.json()["data"]["used_fallback"] is True
    assert problem not in response.text
    assert "负责核心模块" not in response.text
    assert "目标岗位" not in response.text
    provider.assert_awaited_once()


@pytest.mark.parametrize(
    "original, rewrite, unsupported",
    [
        ("使用压测脚本验证接口。", "编写压测脚本验证接口。", True),
        ("没有开发测试工具。", "开发测试工具。", True),
        ("参与项目交付。", "主导项目交付。", True),
        ("自行编写了压测脚本。", "开发压测脚本。", False),
        ("使用监控工具。", "我使用监控工具，未开发工具。", False),
        ("实现订单缓存。", "实现订单缓存，并使用脚本压测。", False),
    ],
)
def test_authorship_and_ownership_require_evidence(original, rewrite, unsupported):
    assert resume_ai.adds_responsibility(original, rewrite) is unsupported


async def test_review_drops_repeat_ownership_inflation(client, resume, db_session, review_upstream):
    review_upstream.side_effect = [_review_response("主导订单系统开发。") for _ in range(2)]
    response = await client.post(f"{RESUMES}/{resume['id']}/ai-review", json={})
    assert response.status_code == 200
    assert response.json()["data"]["suggestions"] == []
    assert review_upstream.await_count == 2
    await _unchanged(db_session, resume)
