from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import get_settings
from app.providers.llm import LLMProvider, MockLLMProvider, create_llm_provider
from app.schemas.resume import ResumeContent
from app.schemas.resume_ai import (
    JdClarificationItem,
    JdMatchedItem,
    JdMatchOutput,
    JdRealGapItem,
)
from app.services.resume_ai.guards import (
    build_jd_match_messages,
    detect_fabricated_metrics,
    normalize_bullet_path,
    sanitize_fabricated_metrics,
)
from app.services.resume_ai.review import collect_resume_evidence

TOPIC_ALIASES: dict[str, tuple[str, ...]] = {
    "mysql.index": ("mysql", "索引", "回表", "B+树", "覆盖索引"),
    "mysql.transaction": ("事务", "mvcc", "隔离级别", "幻读", "间隙锁"),
    "mysql.optimization": ("慢查询", "分库分表", "explain", "sql调优"),
    "redis.persistence": ("持久化", "rdb", "aof"),
    "redis.consistency": ("缓存一致", "缓存穿透", "缓存击穿", "缓存雪崩"),
    "redis.distributed_lock": ("分布式锁", "redisson", "redlock", "setnx"),
    "redis.cluster": ("redis集群", "哨兵", "sentinel", "cluster", "槽位"),
    "kafka.idempotency": ("幂等", "重复消费", "顺序消费"),
    "kafka.reliability": ("消息可靠", "消息丢失", "削峰", "积压"),
    "network.tcp": ("tcp", "握手", "拥塞控制", "time_wait"),
    "network.http": ("http", "https", "tls", "http2", "http3"),
    "os.process_thread": ("进程", "线程", "协程", "线程池"),
    "os.io_multiplexing": ("epoll", "io多路复用", "零拷贝", "reactor"),
    "lang.concurrency": ("并发", "cas", "aqs", "jmm", "channel"),
    "lang.gc": ("垃圾回收", "jvm gc", "三色标记", "oom"),
    "arch.rate_limit": ("限流", "熔断", "降级", "令牌桶"),
    "arch.distributed_tx": ("分布式事务", "tcc", "saga", "2pc"),
    "arch.system_design": ("高并发", "系统设计", "秒杀", "feed流"),
    "js.event_loop": ("event loop", "事件循环", "宏任务", "微任务"),
    "js.closure_proto": ("闭包", "作用域", "原型链", "this指向"),
    "ts.type_system": ("typescript", "泛型", "协变", "逆变", "条件类型"),
    "react.fiber_hooks": ("react", "fiber", "hooks", "useeffect"),
    "react.state_perf": ("zustand", "redux", "渲染优化", "重渲染"),
    "vue.reactivity": ("vue", "响应式", "proxy", "pinia"),
    "browser.rendering": ("浏览器渲染", "重排", "重绘", "合成层"),
    "browser.performance": ("lcp", "cls", "inp", "首屏", "core web vitals"),
    "browser.security": ("xss", "csrf", "cors", "csp", "同源策略"),
    "fe.engineering": ("vite", "webpack", "tree shaking", "monorepo"),
    "llm.transformer": ("transformer", "attention", "注意力机制", "kv cache"),
    "llm.post_training": ("sft", "rlhf", "dpo", "微调", "对齐训练"),
    "rag.retrieval": ("rag", "embedding", "bm25", "rrf", "混合召回"),
    "rag.evaluation": ("幻觉", "ragas", "忠实度", "召回率"),
    "agent.architecture": ("agent", "工具调用", "mcp", "react规划"),
    "agent.memory": ("长期记忆", "知识图谱", "上下文工程"),
    "llm.inference": ("vllm", "pagedattention", "量化", "推理加速"),
    "ml.metrics": ("auc", "precision", "recall", "过拟合", "数据泄露"),
    "pm.requirement": ("需求分析", "用户调研", "痛点", "优先级"),
    "pm.metrics_tree": ("北极星指标", "转化漏斗", "留存", "数据下钻"),
    "pm.ab_test": ("a/b实验", "灰度发布", "实验分组", "显著性"),
    "pm.monetization": ("roi", "ltv", "cac", "商业化", "定价"),
    "pm.ai_product": ("ai产品", "幻觉兜底", "badcase", "评测设计"),
    "pm.collaboration": ("跨部门", "协作推进", "向上管理", "需求变更"),
    "ops.acquisition": ("获客", "渠道", "拉新", "投放roi"),
    "ops.retention": ("留存", "召回", "rfm", "促活"),
    "ops.campaign": ("活动策划", "大促", "618", "双11"),
    "ops.content": ("内容运营", "创作者", "内容生态", "冷启动"),
    "beh.project_ownership": ("个人贡献", "核心职责", "项目经历", "个人产出"),
    "beh.tradeoff": ("方案取舍", "技术选型", "方案对比", "权衡"),
    "beh.troubleshoot": ("故障排查", "根因定位", "复盘改进", "线上故障"),
    "beh.conflict": ("团队分歧", "说服", "跨团队", "冲突协调"),
    "beh.motivation": ("职业规划", "岗位动机", "为什么投", "未来规划"),
    # Explicitly referenced by module 06's JD comparison example.
    "devops.k8s": ("kubernetes", "k8s", "容器集群", "集群排障"),
}


@dataclass(frozen=True)
class ValidatedJdMatch:
    output: JdMatchOutput
    clarification_items: list[tuple[JdClarificationItem, str, str]]


def topic_key_for_requirement(requirement: str) -> str | None:
    normalized = requirement.casefold()
    for topic_key, aliases in TOPIC_ALIASES.items():
        if any(alias.casefold() in normalized for alias in aliases):
            return topic_key
    return None


def _split_requirements(raw_text: str) -> list[str]:
    values: list[str] = []
    for line in raw_text.splitlines():
        clean = re.sub(r"^\s*(?:[-*•]|\d+[.)、])\s*", "", line).strip()
        clean = re.sub(r"^(?:#{1,6}\s*)?(?:岗位职责|职位描述|任职要求)\s*[:：]?\s*", "", clean)
        if not clean or clean.startswith("#"):
            continue
        for part in re.split(r"[；;。]", clean):
            part = part.strip()
            if part:
                values.extend(part[start : start + 600] for start in range(0, len(part), 600))
    return list(dict.fromkeys(values))[:40]


def _mock_match(content: ResumeContent, raw_jd_text: str) -> JdMatchOutput:
    resume_sources = collect_resume_evidence(content)
    matched: list[JdMatchedItem] = []
    clarification: list[JdClarificationItem] = []
    gaps: list[JdRealGapItem] = []
    for requirement in _split_requirements(raw_jd_text):
        topic_key = topic_key_for_requirement(requirement)
        if topic_key is None:
            continue
        aliases = TOPIC_ALIASES[topic_key]
        relevant = [
            (path, text)
            for path, text in resume_sources.items()
            if any(alias.casefold() in text.casefold() for alias in aliases)
        ]
        if relevant:
            path, evidence = relevant[0]
            matched.append(
                JdMatchedItem(
                    jd_requirement=requirement,
                    resume_evidence=evidence,
                    section_path=path,
                )
            )
        else:
            gaps.append(
                JdRealGapItem(
                    jd_requirement=requirement,
                    topic_key=topic_key,
                    advice="简历中没有找到这项能力的经历证据，请如实说明并加入后续准备。",
                )
            )
    return JdMatchOutput(
        summary_note="演示模式仅对照能识别的岗位关键词，未识别的要求请手动核对。",
        matched=matched,
        needs_clarification=clarification,
        real_gaps=gaps,
    )


def _verified_bullet(
    item: JdMatchedItem | JdClarificationItem,
    folded_jd: str,
    resume_sources: dict[str, str],
) -> tuple[str, str] | None:
    if item.jd_requirement.casefold() not in folded_jd:
        return None
    try:
        path = normalize_bullet_path(item.section_path)
    except ValueError:
        return None
    text = resume_sources.get(path)
    if text is None:
        return None
    if isinstance(item, JdClarificationItem):
        if item.current_resume_text != text or item.evidence_quote not in text:
            return None
    elif item.resume_evidence not in text:
        return None
    return path, text


def _validate_match(
    output: JdMatchOutput, content: ResumeContent, raw_jd_text: str
) -> ValidatedJdMatch:
    resume_sources = collect_resume_evidence(content)
    folded_jd = raw_jd_text.casefold()
    validated_matched: list[JdMatchedItem] = []
    for match in output.matched:
        bullet = _verified_bullet(match, folded_jd, resume_sources)
        if bullet is not None:
            path, _ = bullet
            validated_matched.append(match.model_copy(update={"section_path": path}))

    clarification_rows: list[tuple[JdClarificationItem, str, str]] = []
    for item in output.needs_clarification:
        bullet = _verified_bullet(item, folded_jd, resume_sources)
        if bullet is None:
            continue
        path, current_text = bullet
        suggested = item.suggested_rewrite
        if detect_fabricated_metrics(current_text, suggested):
            suggested = sanitize_fabricated_metrics(current_text, suggested)
        validated = item.model_copy(update={"section_path": path, "suggested_rewrite": suggested})
        clarification_rows.append((validated, path, item.evidence_quote))

    validated_gaps = [
        item
        for item in output.real_gaps
        if item.jd_requirement.casefold() in folded_jd and item.topic_key in TOPIC_ALIASES
    ]
    boundary = (
        "本分析基于你的简历文本与 JD 要求对照，仅用于发现表达遗漏与能力缺口，"
        "不代表或预测真实筛选/录用概率。"
    )
    safe_output = JdMatchOutput(
        summary_note=f"{output.summary_note} {boundary}".strip(),
        matched=validated_matched,
        needs_clarification=[item for item, _, _ in clarification_rows],
        real_gaps=validated_gaps,
    )
    return ValidatedJdMatch(output=safe_output, clarification_items=clarification_rows)


async def analyze_jd_match(
    content: ResumeContent,
    raw_jd_text: str,
    *,
    provider: LLMProvider | None = None,
) -> ValidatedJdMatch:
    settings = get_settings()
    model_provider = provider or create_llm_provider(settings)
    if settings.llm_provider == "mock" and isinstance(model_provider, MockLLMProvider):
        output = _mock_match(content, raw_jd_text)
    else:
        resume_text = "\n".join(collect_resume_evidence(content).values())
        messages = build_jd_match_messages(resume_text, raw_jd_text)
        output = await model_provider.complete_structured(
            messages,
            response_model=JdMatchOutput,
            model=settings.llm_model_fast,
            temperature=0.1,
        )

    return _validate_match(output, content, raw_jd_text)
