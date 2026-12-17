from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, UUID, uuid5

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.models import (
    Application,
    InterviewSchedule,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeEdge,
    KnowledgeState,
    LibraryChunk,
    LibraryDocument,
    MemoryIssue,
    MemoryObservation,
    MemorySource,
    Resume,
    ResumeRevision,
    User,
)
from app.providers.embedding import EmbeddingProvider, MockEmbeddingProvider
from app.providers.storage import StorageProvider, create_storage_provider

DEMO_EMAIL = "demo@lockoffer.ai"
DEMO_PASSWORD = "Demo123456!"
_PASSWORD_HASHER = PasswordHasher()

_TOPICS = (
    {
        "topic_key": "mysql.index",
        "topic_label": "MySQL 索引与回表",
        "domain_group": "数据库",
        "status": "mastered",
        "mastery_score": 94,
        "mu": 1.35,
        "variance": 0.12,
        "prob_below_threshold": 0.04,
        "quote": "我用覆盖索引减少了回表，并通过执行计划确认扫描行数下降。",
        "score": 0.94,
    },
    {
        "topic_key": "mysql.transaction",
        "topic_label": "事务隔离与 MVCC",
        "domain_group": "数据库",
        "status": "proficient",
        "mastery_score": 81,
        "mu": 0.75,
        "variance": 0.22,
        "prob_below_threshold": 0.17,
        "quote": "我结合 Undo Log 和 Read View 解释了快照读的可见性。",
        "score": 0.81,
    },
    {
        "topic_key": "redis.persistence",
        "topic_label": "Redis 持久化",
        "domain_group": "缓存与中间件",
        "status": "mastered",
        "mastery_score": 91,
        "mu": 1.2,
        "variance": 0.14,
        "prob_below_threshold": 0.06,
        "quote": "我说明了 RDB 和 AOF 的恢复顺序与各自的性能取舍。",
        "score": 0.91,
    },
    {
        "topic_key": "redis.distributed_lock",
        "topic_label": "Redis 分布式锁",
        "domain_group": "缓存与中间件",
        "status": "at_risk",
        "mastery_score": 59,
        "mu": 0.12,
        "variance": 0.43,
        "prob_below_threshold": 0.58,
        "quote": "我提到了 SETNX，但没有讲清租约续期和 fencing token。",
        "score": 0.59,
    },
    {
        "topic_key": "kafka.idempotency",
        "topic_label": "消息幂等与顺序消费",
        "domain_group": "消息队列",
        "status": "gap",
        "mastery_score": 34,
        "mu": -0.42,
        "variance": 0.51,
        "prob_below_threshold": 0.84,
        "quote": "我只说了消费端去重，没有覆盖幂等键和重平衡边界。",
        "score": 0.34,
    },
    {
        "topic_key": "network.tcp",
        "topic_label": "TCP 握手挥手与拥塞控制",
        "domain_group": "计算机网络",
        "status": "proficient",
        "mastery_score": 78,
        "mu": 0.62,
        "variance": 0.25,
        "prob_below_threshold": 0.2,
        "quote": "我能按状态变化说明三次握手、四次挥手和 TIME_WAIT。",
        "score": 0.78,
    },
    {
        "topic_key": "os.io_multiplexing",
        "topic_label": "IO 多路复用与 epoll",
        "domain_group": "操作系统",
        "status": "unassessed",
        "mastery_score": 0,
        "mu": 0.0,
        "variance": 1.0,
        "prob_below_threshold": 0.5,
        "quote": "简历中提到维护高并发服务，尚无直接考察该知识点的回答。",
        "score": None,
    },
    {
        "topic_key": "arch.system_design",
        "topic_label": "高并发系统设计",
        "domain_group": "分布式架构",
        "status": "proficient",
        "mastery_score": 76,
        "mu": 0.57,
        "variance": 0.28,
        "prob_below_threshold": 0.22,
        "quote": "我先从读写路径和热点分布说明了服务扩展方案。",
        "score": 0.76,
    },
    {
        "topic_key": "llm.transformer",
        "topic_label": "Transformer 与注意力机制",
        "domain_group": "大模型基础",
        "status": "unassessed",
        "mastery_score": 0,
        "mu": 0.0,
        "variance": 1.0,
        "prob_below_threshold": 0.5,
        "quote": "简历提到接入 AI Agent，尚无 Transformer 原理问答证据。",
        "score": None,
    },
    {
        "topic_key": "rag.retrieval",
        "topic_label": "RAG 切片与混合召回",
        "domain_group": "RAG 与检索",
        "status": "at_risk",
        "mastery_score": 56,
        "mu": 0.04,
        "variance": 0.46,
        "prob_below_threshold": 0.62,
        "quote": "我解释了向量召回，但还需要补充关键词与 RRF 的融合过程。",
        "score": 0.56,
    },
    {
        "topic_key": "beh.project_ownership",
        "topic_label": "项目个人贡献与边界",
        "domain_group": "经历表达",
        "status": "mastered",
        "mastery_score": 90,
        "mu": 1.1,
        "variance": 0.16,
        "prob_below_threshold": 0.07,
        "quote": "我明确区分了本人负责的模块、协作边界和最终交付。",
        "score": 0.9,
    },
    {
        "topic_key": "beh.tradeoff",
        "topic_label": "方案选型与取舍权衡",
        "domain_group": "经历表达",
        "status": "gap",
        "mastery_score": 31,
        "mu": -0.5,
        "variance": 0.55,
        "prob_below_threshold": 0.87,
        "quote": "我给出了最终方案，但没有说明为什么没有选择备选方案。",
        "score": 0.31,
    },
)


def _stable_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"https://lockoffer.ai/demo-seed/{key}")


async def _upsert(
    session: AsyncSession,
    model: type,
    entity_id: UUID,
    values: dict[str, object],
) -> object:
    entity = await session.get(model, entity_id)
    if entity is None:
        entity = model(id=entity_id, **values)
        session.add(entity)
    else:
        for name, value in values.items():
            setattr(entity, name, value)
    return entity


async def _upsert_user(session: AsyncSession) -> User:
    user = await session.scalar(select(User).where(User.email == DEMO_EMAIL))
    if user is None:
        user = User(
            id=_stable_id("user"),
            email=DEMO_EMAIL,
            password_hash=_PASSWORD_HASHER.hash(DEMO_PASSWORD),
            name="林知远",
            target_role="后端研发工程师",
            target_level="senior",
            preferences={"language": "zh-CN", "theme": "atelier"},
        )
        session.add(user)
    else:
        user.name = "林知远"
        user.target_role = "后端研发工程师"
        user.target_level = "senior"
        user.preferences = {"language": "zh-CN", "theme": "atelier"}
        try:
            valid_password = _PASSWORD_HASHER.verify(user.password_hash, DEMO_PASSWORD)
        except VerificationError:
            valid_password = False
        if not valid_password:
            user.password_hash = _PASSWORD_HASHER.hash(DEMO_PASSWORD)
    return user


def _resume_content(*, customized: bool) -> dict[str, object]:
    return {
        "basics": {
            "name": "林知远",
            "headline": (
                "后端研发工程师 · 5 年高并发与分布式系统经验"
                if not customized
                else "后端研发工程师 · 字节跳动定制版（高并发 / 数据一致性）"
            ),
            "phone": "138-0000-2026",
            "email": DEMO_EMAIL,
            "city": "上海",
            "links": [{"label": "GitHub", "url": "https://github.com/lockoffer-demo"}],
            "avatar_url": None,
        },
        "section_order": ["internships", "projects", "education", "skills", "awards"],
        "education": [
            {
                "id": "edu_1",
                "school": "上海交通大学",
                "degree": "硕士 · 计算机科学与技术",
                "start_date": "2017.09",
                "end_date": "2020.06",
                "gpa": "3.85 / 4.0",
                "highlights": ["研究方向：分布式存储与高并发系统"],
            }
        ],
        "internships": [
            {
                "id": "exp_1",
                "company": "云杉科技",
                "role": "高级后端工程师",
                "start_date": "2021.03",
                "end_date": "至今",
                "city": "上海",
                "bullets": [
                    {
                        "id": "b_exp_1",
                        "text": (
                            "负责交易服务的接口设计、容量评估和线上稳定性治理，"
                            "保障大促零资损。"
                        ),
                    },
                    {
                        "id": "b_exp_2",
                        "text": "推动热点读路径多级缓存改造，核心查询 P95 从 180ms 降至 92ms。",
                    },
                ],
            }
        ],
        "projects": [
            {
                "id": "proj_1",
                "name": "订单履约平台",
                "role": "核心开发",
                "start_date": "2023.04",
                "end_date": "2025.02",
                "tech_stack": ["Go", "Kafka", "Redis", "MySQL"],
                "bullets": [
                    {
                        "id": "b_proj_1",
                        "text": (
                            "基于 Kafka 事件驱动拆分履约流程，"
                            "设计业务幂等键与死信重试审计机制。"
                        ),
                    },
                    {
                        "id": "b_proj_2",
                        "text": (
                            "通过 Redis 缓存防击穿与 MySQL 覆盖索引优化，"
                            "支撑大促流量平稳增长。"
                        ),
                    },
                ],
            },
            {
                "id": "proj_2",
                "name": "智能知识助手（RAG）",
                "role": "后端负责人",
                "start_date": "2025.03",
                "end_date": "2026.06",
                "tech_stack": ["Python", "FastAPI", "PostgreSQL", "pgvector"],
                "bullets": [
                    {
                        "id": "b_proj_3",
                        "text": "构建结构感知文档切片、向量召回与关键词 RRF 融合检索链路。",
                    },
                    {
                        "id": "b_proj_4",
                        "text": "为每次生成答案强制保留原文引用来源，便于业务人员逐字核验事实。",
                    },
                ],
            },
        ],
        "skills": [
            {
                "id": "sk_1",
                "category": "编程语言",
                "items": "Go（熟练）、Python（熟练）、SQL（熟练）",
            },
            {
                "id": "sk_2",
                "category": "数据库与中间件",
                "items": (
                    "MySQL（索引与 MVCC）、PostgreSQL（pgvector）、"
                    "Redis（持久化与分布式锁）、Kafka"
                ),
            },
            {
                "id": "sk_3",
                "category": "工程与部署",
                "items": "Docker、Nginx、Linux 性能排查、可观测性建设",
            },
        ],
        "awards": [
            {
                "id": "aw_1",
                "title": "云杉科技年度技术卓越奖",
                "date": "2024.12",
                "detail": "主导双十一大促交易链路压测与零故障交付",
            }
        ],
    }


async def seed_demo(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    storage_provider: StorageProvider | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    now: datetime | None = None,
) -> None:
    """Upsert a complete demo workspace with stable IDs and deterministic embeddings."""
    settings = get_settings()
    anchor = now or datetime.now(UTC)
    if anchor.tzinfo is None:
        raise ValueError("seed time must be timezone-aware")
    storage_provider = storage_provider or create_storage_provider(settings)
    embedding_provider = embedding_provider or MockEmbeddingProvider(settings.embedding_dim)

    resume_primary_id = _stable_id("resume-primary")
    resume_custom_id = _stable_id("resume-bytedance")
    jd_specs = (
        {
            "key": "jd-bytedance-backend",
            "company": "字节跳动",
            "title": "后端研发工程师",
            "role_category": "backend",
            "employment_type": "campus",
            "city": "北京",
            "salary_range": "面议",
            "raw_text": "负责高并发服务设计与研发；熟悉 Go 或 Python、MySQL、Redis、Kafka。",
            "topics": ["arch.system_design", "redis.persistence", "kafka.idempotency"],
        },
        {
            "key": "jd-ant-agent",
            "company": "蚂蚁集团",
            "title": "AI Agent 后端研发",
            "role_category": "ai_agent",
            "employment_type": "campus",
            "city": "杭州",
            "salary_range": "面议",
            "raw_text": "建设 AI Agent 服务，理解 RAG、工具调用、评测与可靠性工程。",
            "topics": ["agent.architecture", "rag.retrieval", "llm.inference"],
        },
        {
            "key": "jd-meituan-infra",
            "company": "美团",
            "title": "基础架构研发工程师",
            "role_category": "backend",
            "employment_type": "full_time",
            "city": "北京",
            "salary_range": "面议",
            "raw_text": "参与基础架构平台建设，解决分布式系统、缓存、消息和数据库问题。",
            "topics": ["redis.distributed_lock", "mysql.transaction", "network.tcp"],
        },
    )
    jd_ids = {spec["key"]: _stable_id(spec["key"]) for spec in jd_specs}

    resume_specs = (
        {
            "id": resume_primary_id,
            "title": "后端研发工程师-完整简历",
            "target_job_id": None,
            "content_json": _resume_content(customized=False),
            "version": 1,
            "is_primary": True,
        },
        {
            "id": resume_custom_id,
            "title": "字节后端研发-定制简历",
            "target_job_id": jd_ids["jd-bytedance-backend"],
            "content_json": _resume_content(customized=True),
            "version": 2,
            "is_primary": False,
        },
    )

    app_specs = (
        {
            "key": "application-bytedance",
            "jd_key": "jd-bytedance-backend",
            "resume_id": resume_custom_id,
            "stage": "interview_1",
            "position_order": 0,
            "notes": "重点准备 Redis 持久化和系统设计。",
        },
        {
            "key": "application-ant",
            "jd_key": "jd-ant-agent",
            "resume_id": resume_primary_id,
            "stage": "applied",
            "position_order": 1,
            "notes": "补充 Agent 工具调用和 RAG 评测案例。",
        },
        {
            "key": "application-meituan",
            "jd_key": "jd-meituan-infra",
            "resume_id": resume_primary_id,
            "stage": "resume_screen",
            "position_order": 2,
            "notes": "跟进基础架构岗位投递进度。",
        },
    )
    app_ids = {spec["key"]: _stable_id(spec["key"]) for spec in app_specs}

    session_specs = (
        {
            "key": "session-byte-mock",
            "application_id": app_ids["application-bytedance"],
            "job_id": jd_ids["jd-bytedance-backend"],
            "resume_id": resume_custom_id,
            "interview_type": "tech_1",
            "days_until_interview": 7,
            "total_score": 78,
            "verdict": "strong_match",
            "completed_at": anchor - timedelta(days=4),
        },
        {
            "key": "session-meituan-mock",
            "application_id": app_ids["application-meituan"],
            "job_id": jd_ids["jd-meituan-infra"],
            "resume_id": resume_primary_id,
            "interview_type": "tech_2",
            "days_until_interview": 12,
            "total_score": 83,
            "verdict": "pass",
            "completed_at": anchor - timedelta(days=2),
        },
    )
    session_ids = {spec["key"]: _stable_id(spec["key"]) for spec in session_specs}

    documents = (
        {
            "key": "document-project-retrospective",
            "title": "订单履约平台项目复盘",
            "folder": "project",
            "filename": "order-fulfillment-retrospective.md",
            "file_content": (
                "# 订单履约平台项目复盘\n\n"
                "负责履约服务的接口与事件流设计。Kafka 消费使用业务幂等键，"
                "失败事件进入重试队列并保留死信审计。\n\n"
                "Redis 缓存热点商品元数据，结合覆盖索引优化数据库查询，"
                "核心查询 P95 从 180ms 降至 92ms。"
            ),
            "chunks": (
                (
                    "订单履约平台项目复盘 / 事件流",
                    "Kafka 消费使用业务幂等键，失败事件进入重试队列并保留死信审计。",
                ),
                (
                    "订单履约平台项目复盘 / 性能优化",
                    "Redis 缓存热点商品元数据，结合覆盖索引优化数据库查询，"
                    "核心查询 P95 从 180ms 降至 92ms。",
                ),
            ),
        },
        {
            "key": "document-backend-interview-notes",
            "title": "后端研发面经与复习笔记",
            "folder": "interview_exp",
            "filename": "backend-interview-notes.md",
            "file_content": (
                "# 后端研发面经与复习笔记\n\n"
                "复习 MySQL MVCC、Redis RDB/AOF、Kafka 幂等消费和 TCP 状态机。\n\n"
                "系统设计回答从容量估算、读写路径、故障隔离和数据一致性展开。"
            ),
            "chunks": (
                (
                    "后端研发面经与复习笔记 / 基础知识",
                    "复习 MySQL MVCC、Redis RDB/AOF、Kafka 幂等消费和 TCP 状态机。",
                ),
                (
                    "后端研发面经与复习笔记 / 系统设计",
                    "系统设计回答从容量估算、读写路径、故障隔离和数据一致性展开。",
                ),
            ),
        },
    )
    file_keys: dict[str, str] = {}
    all_chunk_specs: list[tuple[str, str, str, int, str, str]] = []
    for document in documents:
        raw_bytes = document["file_content"].encode("utf-8")
        file_key = f"demo/{document['filename']}"
        file_keys[document["key"]] = await storage_provider.put(
            file_key, raw_bytes, "text/markdown; charset=utf-8"
        )
        for index, (heading_path, content) in enumerate(document["chunks"]):
            all_chunk_specs.append(
                (
                    document["key"],
                    document["title"],
                    document["folder"],
                    index,
                    heading_path,
                    content,
                )
            )
    vectors = await embedding_provider.embed([spec[-1] for spec in all_chunk_specs])
    if len(vectors) != len(all_chunk_specs) or any(
        len(vector) != settings.embedding_dim for vector in vectors
    ):
        raise ValueError(f"demo embeddings must be {settings.embedding_dim}-dimensional")

    async with session_factory() as session, session.begin():
        user = await _upsert_user(session)
        await session.flush()

        for spec in jd_specs:
            await _upsert(
                session,
                JobDescription,
                jd_ids[spec["key"]],
                {
                    "user_id": user.id,
                    "company": spec["company"],
                    "title": spec["title"],
                    "role_category": spec["role_category"],
                    "employment_type": spec["employment_type"],
                    "city": spec["city"],
                    "salary_range": spec["salary_range"],
                    "source_url": None,
                    "raw_text": spec["raw_text"],
                    "parsed_requirements": [
                        {"topic_key": topic, "weight": 1.0} for topic in spec["topics"]
                    ],
                    "input_hash": hashlib.sha256(spec["raw_text"].encode()).hexdigest(),
                },
            )
        await session.flush()

        for spec in resume_specs:
            await _upsert(
                session,
                Resume,
                spec["id"],
                {
                    "user_id": user.id,
                    "title": spec["title"],
                    "template_id": "atelier-clean",
                    "target_job_id": spec["target_job_id"],
                    "content_json": spec["content_json"],
                    "style_config": {
                        "font_family": "noto-sans",
                        "font_size_pt": 10.0,
                        "line_height": 1.42,
                        "page_margin_mm": 14,
                        "accent_color": "#0F3D3E",
                        "smart_one_page": True,
                    },
                    "version": spec["version"],
                    "is_primary": spec["is_primary"],
                },
            )
            revision_id = _stable_id(f"revision-{spec['id']}-v{spec['version']}")
            await _upsert(
                session,
                ResumeRevision,
                revision_id,
                {
                    "resume_id": spec["id"],
                    "version": spec["version"],
                    "content_json": spec["content_json"],
                    "change_summary": "演示简历初始版本",
                },
            )
        await session.flush()

        for spec in app_specs:
            await _upsert(
                session,
                Application,
                app_ids[spec["key"]],
                {
                    "user_id": user.id,
                    "job_id": jd_ids[spec["jd_key"]],
                    "resume_id": spec["resume_id"],
                    "stage": spec["stage"],
                    "position_order": spec["position_order"],
                    "deadline_at": anchor + timedelta(days=10 + spec["position_order"]),
                    "notes": spec["notes"],
                },
            )
        await session.flush()

        schedule_start = anchor + timedelta(hours=36)
        await _upsert(
            session,
            InterviewSchedule,
            _stable_id("schedule-bytedance-first-round"),
            {
                "user_id": user.id,
                "application_id": app_ids["application-bytedance"],
                "title": "字节跳动后端研发一面",
                "event_type": "interview",
                "start_at": schedule_start,
                "end_at": schedule_start + timedelta(hours=1),
                "location_or_link": "https://meeting.example.test/lockoffer-demo",
                "status": "upcoming",
            },
        )

        for spec in session_specs:
            started_at = spec["completed_at"] - timedelta(minutes=45)
            await _upsert(
                session,
                InterviewSession,
                session_ids[spec["key"]],
                {
                    "user_id": user.id,
                    "session_kind": "mock",
                    "application_id": spec["application_id"],
                    "job_id": spec["job_id"],
                    "resume_id": spec["resume_id"],
                    "interview_type": spec["interview_type"],
                    "days_until_interview": spec["days_until_interview"],
                    "blueprint_json": {
                        "question_count": 2, "mode": "balanced", "demo_transcript": True,
                    },
                    "audio_file_url": None,
                    "status": "completed",
                    "total_score": spec["total_score"],
                    "verdict": spec["verdict"],
                    "report_json": {
                        "is_demo": True,
                        "summary": "回答结构清晰，继续补充证据和方案取舍。",
                        "strengths": ["项目边界清楚", "表达有条理"],
                        "improvements": ["补足边界条件", "说明备选方案"],
                    },
                    "post_checklist": None,
                    "created_at": started_at,
                    "completed_at": spec["completed_at"],
                },
            )
        await session.flush()

        turn_specs = (
            {
                "key": "turn-byte-index",
                "session_key": "session-byte-mock",
                "turn_index": 0,
                "quota_type": "foundation",
                "topic_key": "mysql.index",
                "difficulty_level": 2,
                "question_text": "如何判断一个联合索引是否能覆盖当前查询？",
                "answer_text": "先检查过滤和排序列，再结合执行计划确认是否回表。",
                "score": 88,
                "retry_question_text": None,
                "retry_answer_text": None,
                "retry_score": None,
                "retry_diff_summary": None,
            },
            {
                "key": "turn-byte-redis-retry",
                "session_key": "session-byte-mock",
                "turn_index": 1,
                "quota_type": "jd",
                "topic_key": "redis.persistence",
                "difficulty_level": 2,
                "question_text": "生产环境同时开启 RDB 和 AOF 时，重启如何恢复？",
                "answer_text": "我会先加载 AOF 文件，确保最近写入能够恢复。",
                "score": 52,
                "retry_question_text": "补充说明 RDB、AOF 重写与恢复优先级。",
                "retry_answer_text": (
                    "Redis 优先使用 AOF；重写通过子进程生成精简文件，"
                    "需关注 fork 带来的写时复制开销。"
                ),
                "retry_score": 84,
                "retry_diff_summary": "补上恢复优先级与 AOF 重写代价，答案覆盖更完整。",
            },
            {
                "key": "turn-meituan-design",
                "session_key": "session-meituan-mock",
                "turn_index": 0,
                "quota_type": "system_design",
                "topic_key": "arch.system_design",
                "difficulty_level": 3,
                "question_text": "如何设计可水平扩展的订单查询服务？",
                "answer_text": "先拆分读写路径，再根据热点、缓存一致性和降级目标评估方案。",
                "score": 83,
                "retry_question_text": None,
                "retry_answer_text": None,
                "retry_score": None,
                "retry_diff_summary": None,
            },
        )
        for spec in turn_specs:
            await _upsert(
                session,
                InterviewTurn,
                _stable_id(spec["key"]),
                {
                    "session_id": session_ids[spec["session_key"]],
                    "turn_index": spec["turn_index"],
                    "quota_type": spec["quota_type"],
                    "topic_key": spec["topic_key"],
                    "difficulty_level": spec["difficulty_level"],
                    "question_text": spec["question_text"],
                    "followups_json": [],
                    "answer_text": spec["answer_text"],
                    "audio_duration_sec": None,
                    "score": spec["score"],
                    "evaluation_json": {
                        "feedback": "先给结论，再讲原理、边界和实际取舍。",
                        "evidence_quotes": [spec["answer_text"]],
                    },
                    "retry_question_text": spec["retry_question_text"],
                    "retry_answer_text": spec["retry_answer_text"],
                    "retry_score": spec["retry_score"],
                    "retry_diff_summary": spec["retry_diff_summary"],
                },
            )
        await session.flush()

        source_ids: dict[str, UUID] = {}
        for index, topic in enumerate(_TOPICS):
            topic_key = str(topic["topic_key"])
            source_id = _stable_id(f"memory-source-{topic_key}")
            source_ids[topic_key] = source_id
            is_unassessed = topic["status"] == "unassessed"
            source_time = anchor - timedelta(days=12 + index)
            await _upsert(
                session,
                MemorySource,
                source_id,
                {
                    "source_key": f"demo-seed:{topic_key}",
                    "user_id": user.id,
                    "source_type": "resume_claim" if is_unassessed else "mock_interview",
                    "ref_id": resume_primary_id if is_unassessed else session_ids[
                        "session-byte-mock" if index % 2 == 0 else "session-meituan-mock"
                    ],
                    "version": 1,
                    "reliability": 0.3 if is_unassessed else 1.0,
                    "occurred_at": source_time,
                    "content_text": str(topic["quote"]),
                    "is_superseded": False,
                },
            )
            observation_hash = hashlib.sha256(
                f"demo-observation:{topic_key}:v1".encode()
            ).hexdigest()
            await _upsert(
                session,
                MemoryObservation,
                _stable_id(f"memory-observation-{topic_key}"),
                {
                    "user_id": user.id,
                    "source_id": source_id,
                    "input_hash": observation_hash,
                    "observer_version": "demo-v1",
                    "topic_key": topic_key,
                    "topic_label": topic["topic_label"],
                    "domain_group": topic["domain_group"],
                    "observation_type": "resume_claim" if is_unassessed else "interview_answer",
                    "score_normalized": topic["score"],
                    "difficulty_level": 2,
                    "weight_fraction": 1.0,
                    "quote": topic["quote"],
                    "observed_at": source_time,
                },
            )
            assessed_at = None if is_unassessed else source_time
            next_review = (
                anchor + timedelta(days=2)
                if topic["status"] in {"at_risk", "gap"}
                else anchor + timedelta(days=14)
            )
            if is_unassessed:
                next_review = anchor + timedelta(days=1)
            await _upsert(
                session,
                KnowledgeState,
                _stable_id(f"knowledge-state-{topic_key}"),
                {
                    "user_id": user.id,
                    "topic_key": topic_key,
                    "topic_label": topic["topic_label"],
                    "domain_group": topic["domain_group"],
                    "mu": topic["mu"],
                    "variance": topic["variance"],
                    "stability_days": 120.0 if topic["status"] == "mastered" else 60.0,
                    "mastery_score": topic["mastery_score"],
                    "status": topic["status"],
                    "prob_below_threshold": topic["prob_below_threshold"],
                    "direct_question_count_180d": 0.0 if is_unassessed else 2.0,
                    "spans_multiple_days": not is_unassessed and index % 2 == 0,
                    "last_assessed_at": assessed_at,
                    "next_review_at": next_review,
                },
            )
            if topic["status"] in {"at_risk", "gap"}:
                await _upsert(
                    session,
                    MemoryIssue,
                    _stable_id(f"memory-issue-{topic_key}"),
                    {
                        "issue_key": f"demo-knowledge-gap:{topic_key}",
                        "user_id": user.id,
                        "issue_type": "knowledge_gap",
                        "topic_key": topic_key,
                        "title": f"需要加强：{topic['topic_label']}",
                        "evidence_ids": [str(source_id)],
                        "severity": "high" if topic["status"] == "gap" else "medium",
                        "status": "open",
                    },
                )
        await session.flush()

        for source_key, target_key in (
            ("redis.persistence", "redis.distributed_lock"),
            ("beh.project_ownership", "beh.tradeoff"),
        ):
            await _upsert(
                session,
                KnowledgeEdge,
                _stable_id(f"knowledge-edge-{source_key}-{target_key}"),
                {
                    "user_id": user.id,
                    "source_key": source_key,
                    "target_key": target_key,
                    "edge_type": "shared_factor",
                    "weight": 0.35,
                },
            )

        document_ids = {spec["key"]: _stable_id(spec["key"]) for spec in documents}
        for spec in documents:
            file_bytes = spec["file_content"].encode("utf-8")
            await _upsert(
                session,
                LibraryDocument,
                document_ids[spec["key"]],
                {
                    "user_id": user.id,
                    "folder": spec["folder"],
                    "title": spec["title"],
                    "file_type": "text/markdown",
                    "file_url": file_keys[spec["key"]],
                    "file_size_bytes": len(file_bytes),
                    "parse_status": "completed",
                    "chunk_count": len(spec["chunks"]),
                },
            )
        await session.flush()

        for index, spec in enumerate(all_chunk_specs):
            doc_key, _title, _folder, chunk_index, heading_path, content = spec
            await _upsert(
                session,
                LibraryChunk,
                _stable_id(f"chunk-{doc_key}-{chunk_index}"),
                {
                    "document_id": document_ids[doc_key],
                    "user_id": user.id,
                    "chunk_index": chunk_index,
                    "heading_path": heading_path,
                    "content": content,
                    "embedding": vectors[index],
                    "tsv": func.to_tsvector("simple", content),
                },
            )


async def _main() -> None:
    settings = get_settings()
    if settings.app_env == "test":
        database_url = settings.database_url_test
        if not database_url:
            raise ValueError("DATABASE_URL_TEST is required when APP_ENV=test")
        if not (make_url(database_url).database or "").endswith("_test"):
            raise ValueError("demo seed in test mode requires a database ending in _test")
    else:
        database_url = settings.database_url
    engine = create_async_engine(database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        await seed_demo(session_factory)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
