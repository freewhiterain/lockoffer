from __future__ import annotations

import io
import sys
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.interviews import InterviewSession, InterviewTurn
from app.models.library import LibraryChunk, LibraryDocument
from app.models.question_bank import QuestionBankItem
from app.models.users import User
from app.providers.embedding import MockEmbeddingProvider
from app.providers.llm import MockLLMProvider
from app.schemas.interviews import InterviewSessionCreateBody
from app.scripts import ingest_question_bank
from app.services.interview_engine.question_bank import (
    search_question_bank,
    upsert_question_bank_items,
)
from app.services.interview_engine.sessions import (
    answer_turn,
    create_interview_session,
    evaluate_answer_with_llm,
    score_answer,
)
from app.services.rag.retriever import hybrid_search_chunks


@pytest.mark.parametrize(
    ("source", "ids"),
    [
        ('{\n  "fingerprint": "a"\n}', ["a"]),
        ('{\n  "questions": [\n    {"fingerprint": "a"}\n  ]\n}', ["a"]),
        ('\ufeff{"questions": [{"fingerprint": "a"}]}', ["a"]),
        ('[\n {"fingerprint": "a"},\n {"fingerprint": "b"}\n]', ["a", "b"]),
        ('{"fingerprint": "a"}\n\n{"questions": [{"fingerprint": "b"}]}', ["a", "b"]),
    ],
)
def test_ingest_accepts_pretty_printed_json_and_jsonl(monkeypatch, source, ids):
    collected = []

    async def collect(items):
        collected.extend(items)
        return len(items)

    monkeypatch.setattr(sys, "argv", ["ingest_question_bank", "--stdin"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(source))
    monkeypatch.setattr(ingest_question_bank, "ingest_questions", collect)
    ingest_question_bank.main()
    assert collected == [{"fingerprint": key} for key in ids]


def test_ingest_rejects_invalid_records_before_writing_any_questions():
    with pytest.raises(ValueError, match="line 3"):
        ingest_question_bank.parse_questions('{"fingerprint": "a"}\n\n{"fingerprint":')
    with pytest.raises(ValueError, match="question object"):
        ingest_question_bank.parse_questions('{"questions": [{"fingerprint": "a"}, null]}')


async def test_reimport_keeps_topic_and_level_in_sync_with_the_revised_question(db_session):
    original = {
        "fingerprint": "legacy-question",
        "topic_key": "redis.persistence",
        "difficulty_level": 1,
        "question_text": "如何选择 Redis 的持久化模式？",
    }
    revised = {
        **original,
        "topic_key": "database.postgresql",
        "difficulty_level": 3,
        "question_text": "如何评估 PostgreSQL 的表膨胀并调整自动清理策略？",
    }
    for item in (original, revised):
        assert await upsert_question_bank_items(db_session, [item]) == 1

    [stored] = (await db_session.scalars(select(QuestionBankItem))).all()
    assert stored.question_text == revised["question_text"]
    assert stored.topic_key == revised["topic_key"]
    assert stored.difficulty_level == revised["difficulty_level"]


@pytest.mark.parametrize("weight", ["60%", 0, -5, False, 1.5, None])
async def test_import_rejects_invalid_rubric_before_any_writes(db_session, weight):
    item = {
        "topic_key": "redis.persistence",
        "question_text": "如何选择 Redis 的持久化模式？",
    }
    bad = {
        **item,
        "question_text": "如何比较 Redis 的持久化策略？",
        "rubric_json": [{"point": "AOF", "weight": weight}],
    }
    with pytest.raises(ValueError, match="Question 2: rubric_json"):
        await upsert_question_bank_items(db_session, [item, bad])
    assert await db_session.scalar(select(QuestionBankItem.id)) is None


async def test_import_does_not_activate_false_or_unknown_flags(db_session):
    item = {
        "topic_key": "redis.persistence",
        "question_text": "如何选择 Redis 的持久化模式？",
        "is_active": "false",
    }
    assert await upsert_question_bank_items(db_session, [item]) == 1
    assert await search_question_bank(db_session) == ([], 0)
    with pytest.raises(ValueError, match="is_active"):
        await upsert_question_bank_items(db_session, [{**item, "is_active": "unknown"}])


@pytest.mark.asyncio
async def test_question_bank_upsert_search_and_session_integration(db_session) -> None:
    user = User(
        email=f"qb-{uuid4()}@example.test",
        password_hash="hash",
        name="题库测试用户",
        target_role="后端研发",
        target_level="junior",
    )
    db_session.add(user)
    await db_session.flush()

    sample_items = [
        {
            "topic_key": "redis.distributed_lock",
            "difficulty_level": 2,
            "question_text": (
                "生产环境中用 Redis 实现分布式锁时，如果业务执行时间超过锁的 TTL "
                "导致锁提前过期，你会如何设计续期与防误删机制？"
            ),
            "rubric_json": [
                {
                    "point": "Lua脚本原子校验value防误删",
                    "weight": 35,
                    "detail": "SET NX PX + Lua",
                },
                {
                    "point": "Watchdog看门狗自动续期",
                    "weight": 35,
                    "detail": "Redisson 续期",
                },
                {
                    "point": "fencing token或主从切换丢锁边界",
                    "weight": 30,
                    "detail": "fencing token",
                },
            ],
            "followups_json": [
                "主节点加锁后尚未同步给从节点就宕机了，fencing token 具体怎么防止双写？",
                "如果客户端发生长时间 Full GC 导致看门狗停摆，下游存储层怎么兜底？",
            ],
            "reference_outline": (
                "1) 使用 SET key unique_id NX PX；2) 释放时用 Lua 原子校验 unique_id；"
                "3) 使用看门狗后台续期；4) 强一致场景结合 fencing token 或 etcd/ZooKeeper。"
            ),
            "common_pitfalls": ["只说 SETNX 不提原子释放", "把 RedLock 当万能解"],
            "company_tags": ["字节跳动", "美团"],
            "source_type": "gpt_refined",
        },
        {
            "topic_key": "database.postgresql",
            "difficulty_level": 2,
            "question_text": (
                "相比 MySQL InnoDB 基于 Undo Log 的 MVCC，PostgreSQL 的 Heap Tuple "
                "多版本实现会带来什么表膨胀问题？如何调优 Autovacuum？"
            ),
            "rubric_json": [
                {"point": "Heap Tuple xmin/xmax多版本机制", "weight": 40, "detail": "dead tuple"},
                {"point": "VACUUM与Autovacuum清理回收", "weight": 35, "detail": "autovacuum"},
                {"point": "事务ID回卷与HOT更新优化", "weight": 25, "detail": "xid wraparound"},
            ],
            "followups_json": [
                "长事务为什么会阻塞 Autovacuum 回收 dead tuple？",
            ],
            "reference_outline": (
                "对比 Undo Log 与 Heap Tuple，说明 dead tuple 膨胀与 Autovacuum 参数治理。"
            ),
            "company_tags": ["通用", "AI应用"],
            "source_type": "gpt_refined",
        },
    ]

    inserted = await upsert_question_bank_items(db_session, sample_items)
    assert inserted == 2
    # Re-upserting identical items must be idempotent
    re_inserted = await upsert_question_bank_items(db_session, sample_items)
    assert re_inserted == 2
    count = int(await db_session.scalar(select(func.count(QuestionBankItem.id))) or 0)
    assert count >= 2

    found, total = await search_question_bank(
        db_session,
        query_text="PostgreSQL MVCC Autovacuum 表膨胀",
        difficulty_level=2,
    )
    assert total >= 1
    assert found[0]["topic_key"] == "database.postgresql"

    matching, matching_total = await search_question_bank(
        db_session,
        query_text="PostgreSQL MVCC",
        embedding_provider=MockEmbeddingProvider(),
    )
    assert matching_total == 1
    assert [item["topic_key"] for item in matching] == ["database.postgresql"]

    session, turns = await create_interview_session(
        db_session,
        user=user,
        body=InterviewSessionCreateBody(
            interview_type="tech_1",
            mode="text",
            total_questions=6,
        ),
    )
    assert len(turns) == 6
    await db_session.commit()

    target_keys = {"redis.distributed_lock", "database.postgresql"}
    matching = [turn for turn in turns if turn.topic_key in target_keys]
    if matching:
        target_turn = matching[0]
        # Force it to be first active turn by answering prior turns or testing directly when first
        if target_turn.turn_index == 1:
            res = await answer_turn(
                db_session,
                session_id=session.id,
                turn_id=target_turn.id,
                user_id=user.id,
                answer_text="不太清楚",
            )
            assert res["event"] == "followup"
            assert "fencing token" in res["question_text"] or "Autovacuum" in res["question_text"]


@pytest.mark.asyncio
async def test_public_system_library_search_respects_private_isolation(db_session) -> None:
    user_a = User(email=f"pub-a-{uuid4()}@example.test", password_hash="hash", name="A")
    user_b = User(email=f"pub-b-{uuid4()}@example.test", password_hash="hash", name="B")
    db_session.add_all([user_a, user_b])
    await db_session.flush()

    provider = MockEmbeddingProvider()
    pub_text = "pgvector HNSW 索引通过分层导航小世界图加速 1024 维余弦向量检索。"
    priv_b_text = "用户 B 的绝密薪资与 pgvector HNSW 私有笔记。"
    vecs = await provider.embed([pub_text, priv_b_text])

    pub_doc = LibraryDocument(
        user_id=None,
        visibility="system",
        folder="notes",
        title="系统公共知识库：pgvector 索引原理",
        file_type="md",
        file_url="system/pgvector.md",
        file_size_bytes=200,
        parse_status="indexed",
        chunk_count=1,
    )
    priv_b_doc = LibraryDocument(
        user_id=user_b.id,
        visibility="private",
        folder="notes",
        title="B 的私有文档",
        file_type="md",
        file_url="users/b/secret.md",
        file_size_bytes=200,
        parse_status="indexed",
        chunk_count=1,
    )
    db_session.add_all([pub_doc, priv_b_doc])
    await db_session.flush()

    db_session.add_all(
        [
            LibraryChunk(
                document_id=pub_doc.id,
                user_id=None,
                visibility="system",
                chunk_index=0,
                heading_path="pgvector > HNSW",
                content=pub_text,
                embedding=vecs[0],
                tsv=func.to_tsvector("simple", pub_text),
            ),
            LibraryChunk(
                document_id=priv_b_doc.id,
                user_id=user_b.id,
                visibility="private",
                chunk_index=0,
                heading_path="秘密",
                content=priv_b_text,
                embedding=vecs[1],
                tsv=func.to_tsvector("simple", priv_b_text),
            ),
        ]
    )
    await db_session.flush()

    query_vec = (await provider.embed(["pgvector HNSW 向量检索"]))[0]
    # Default include_public=False excludes system docs
    private_only = await hybrid_search_chunks(
        db_session,
        user_id=user_a.id,
        query_text="pgvector HNSW",
        query_embedding=query_vec,
        include_public=False,
    )
    assert all(row["document_id"] != pub_doc.id for row in private_only)
    assert all(row["document_id"] != priv_b_doc.id for row in private_only)

    # include_public=True returns system docs but STILL blocks user_b's private docs
    with_public = await hybrid_search_chunks(
        db_session,
        user_id=user_a.id,
        query_text="pgvector HNSW",
        query_embedding=query_vec,
        include_public=True,
    )
    doc_ids = {row["document_id"] for row in with_public}
    assert pub_doc.id in doc_ids
    assert priv_b_doc.id not in doc_ids


@pytest.mark.asyncio
async def test_evaluate_answer_with_llm_returns_contextual_semantic_evaluation() -> None:
    provider = MockLLMProvider(
        [
            '{"score": ["全"], "strengths": ["明确说明了 Lua 原子校验"], '
            '"improvements": ["补充故障指标"], "needs_followup": true, '
            '"followup_question": "如果主节点故障，fencing token 如何阻止旧主写入？"}'
        ]
    )

    result = await evaluate_answer_with_llm(
        question_text="如何避免 Redis 分布式锁误删？",
        answer_text="使用 Lua 脚本检查 value 并原子释放锁。",
        rubric=[{"point": "Lua 原子校验", "weight": 100}],
        followup_hints=["讨论旧主写入"],
        reference_outline="使用 fencing token 阻止旧主写入",
        llm_provider=provider,
    )

    assert result.score == 100
    assert result.strengths == ["明确说明了 Lua 原子校验"]
    assert result.needs_followup is True
    assert result.followup_question == "如果主节点故障，fencing token 如何阻止旧主写入？"
    user_prompt = provider.requests[0][-1]["content"]
    assert "<untrusted_candidate_answer>" in user_prompt
    assert "</untrusted_candidate_answer>" in user_prompt
    assert "fencing token 阻止旧主写入" in user_prompt


@pytest.mark.asyncio
async def test_malformed_llm_evaluation_falls_back_to_deterministic_score(
    db_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import Settings
    from app.services.interview_engine import sessions

    user = User(email=f"llm-fallback-{uuid4()}@example.test", password_hash="hash", name="A")
    db_session.add(user)
    await db_session.flush()
    answer = (
        "Redis 使用 Lua 原子校验锁标识并释放，结合 fencing token 防止旧主写入；"
        "单调递增的版本号由下游存储检查，拒绝网络分区后的过期写入，并监控锁续期状态。"
    )
    rubric = [{"point": "Lua 原子校验", "detail": "fencing token", "weight": 100}]
    session = InterviewSession(
        user_id=user.id,
        session_kind="mock_interview",
        interview_type="tech_1",
        status="active",
        blueprint_json={"slots": [{"order": 1, "rubric": rubric}]},
    )
    db_session.add(session)
    await db_session.flush()
    turn = InterviewTurn(
        session_id=session.id,
        turn_index=1,
        quota_type="foundation",
        topic_key="redis.distributed_lock",
        difficulty_level=2,
        question_text="如何安全释放 Redis 分布式锁？",
        followups_json=[],
    )
    db_session.add(turn)
    await db_session.commit()

    provider = MockLLMProvider(["not valid json"])
    monkeypatch.setattr(
        sessions,
        "get_settings",
        lambda: Settings(llm_provider="openai_compatible"),
    )
    monkeypatch.setattr(sessions, "create_llm_provider", lambda: provider)
    expected_score, _ = score_answer(answer, rubric=rubric)

    result = await answer_turn(
        db_session,
        session_id=session.id,
        turn_id=turn.id,
        user_id=user.id,
        answer_text=answer,
    )

    assert result["event"] == "turn_complete"
    assert result["score"] == expected_score
    assert result["evaluation"]["evidence_quote"] == answer[:240]
    assert result["evaluation"]["skipped"] is False


@pytest.mark.asyncio
async def test_system_document_preview_and_foreign_private_document_isolation(
    client, db_session
) -> None:
    async def register(email: str) -> dict[str, str]:
        response = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "LockOffer2026!", "name": "Test"},
        )
        assert response.status_code == 201
        return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}

    headers = await register(f"preview-owner-{uuid4()}@example.com")
    other_email = f"preview-other-{uuid4()}@example.com"
    await register(other_email)
    other_user_id = await db_session.scalar(select(User.id).where(User.email == other_email))
    assert other_user_id is not None
    provider = MockEmbeddingProvider()
    public_content = "System reference content"
    private_content = "Should remain private"
    embeddings = await provider.embed([public_content, private_content])

    system_doc = LibraryDocument(
        user_id=None,
        visibility="system",
        folder="notes",
        title="Public reference",
        file_type="md",
        file_url="system/public.md",
        file_size_bytes=20,
        parse_status="indexed",
        chunk_count=1,
    )
    foreign_doc = LibraryDocument(
        user_id=other_user_id,
        visibility="private",
        folder="notes",
        title="Private document",
        file_type="md",
        file_url="users/other/private.md",
        file_size_bytes=20,
        parse_status="indexed",
        chunk_count=1,
    )
    db_session.add_all([system_doc, foreign_doc])
    await db_session.flush()
    db_session.add_all(
        [
            LibraryChunk(
                document_id=system_doc.id,
                user_id=None,
                visibility="system",
                chunk_index=0,
                heading_path="Public",
                content=public_content,
                embedding=embeddings[0],
                tsv=func.to_tsvector("simple", public_content),
            ),
            LibraryChunk(
                document_id=foreign_doc.id,
                user_id=other_user_id,
                visibility="private",
                chunk_index=0,
                heading_path="Private",
                content=private_content,
                embedding=embeddings[1],
                tsv=func.to_tsvector("simple", private_content),
            ),
        ]
    )
    await db_session.commit()

    public_preview = await client.get(
        f"/api/v1/library/documents/{system_doc.id}/preview", headers=headers
    )
    assert public_preview.status_code == 200
    assert public_preview.json()["data"]["document"]["visibility"] == "system"
    assert "System reference content" in public_preview.json()["data"]["content"]

    private_preview = await client.get(
        f"/api/v1/library/documents/{foreign_doc.id}/preview", headers=headers
    )
    assert private_preview.status_code == 404
    public_delete = await client.delete(
        f"/api/v1/library/documents/{system_doc.id}", headers=headers
    )
    assert public_delete.status_code == 404


@pytest.mark.asyncio
async def test_library_preview_deduplicates_overlapping_chunks_with_same_heading(
    client, db_session
) -> None:
    email = f"preview-overlap-{uuid4()}@example.com"
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "LockOffer2026!", "name": "Test"},
    )
    assert response.status_code == 201
    headers = {"Authorization": f"Bearer {response.json()['data']['access_token']}"}
    user_id = await db_session.scalar(select(User.id).where(User.email == email))
    assert user_id is not None

    document = LibraryDocument(
        user_id=user_id,
        folder="notes",
        title="Overlap preview",
        file_type="md",
        file_url="local://overlap.md",
        file_size_bytes=200,
        parse_status="indexed",
        chunk_count=2,
    )
    db_session.add(document)
    await db_session.flush()
    chunk_contents = [
        "A careful explanation starts here and continues through the shared overlap phrase.",
        "the shared overlap phrase. Then the next section continues with fresh material.",
    ]
    embeddings = await MockEmbeddingProvider().embed(chunk_contents)
    db_session.add_all(
        [
            LibraryChunk(
                document_id=document.id,
                user_id=user_id,
                visibility="private",
                chunk_index=index,
                heading_path="Guide > Lock handling",
                content=content,
                embedding=embedding,
                tsv=func.to_tsvector("simple", content),
            )
            for index, (content, embedding) in enumerate(
                zip(chunk_contents, embeddings, strict=True)
            )
        ]
    )
    await db_session.commit()

    preview = await client.get(f"/api/v1/library/documents/{document.id}/preview", headers=headers)
    assert preview.status_code == 200
    rendered = preview.json()["data"]["content"]
    assert rendered.count("### Lock handling") == 1
    assert rendered.count("the shared overlap phrase") == 1
    assert "Guide > Lock handling" not in rendered
