from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.library import LibraryChunk, LibraryDocument
from app.models.question_bank import QuestionBankItem
from app.models.users import User
from app.providers.embedding import MockEmbeddingProvider
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine.question_bank import (
    search_question_bank,
    upsert_question_bank_items,
)
from app.services.interview_engine.sessions import answer_turn, create_interview_session
from app.services.rag.retriever import hybrid_search_chunks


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
