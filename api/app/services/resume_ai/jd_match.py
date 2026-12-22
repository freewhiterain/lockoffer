"""Match model decisions to server-owned JD requirements and exact resume evidence."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from app.core.config import get_settings
from app.providers.llm import LLMProvider, MockLLMProvider, create_llm_provider
from app.schemas.resume import ResumeContent
from app.schemas.resume_ai import (
    JdClarificationItem,
    JdDecision,
    JdDecisions,
    JdMatchedItem,
    JdMatchOutput,
    JdRealGapItem,
    JdUnresolvedItem,
)
from app.services.memory_engine.taxonomy import normalize_topic
from app.services.resume_ai.guards import (
    adds_responsibility,
    build_jd_match_messages,
    detect_fabricated_metrics,
)
from app.services.resume_export import has_edit_marker

_MAX_REQUIREMENTS = 40
_HEADING = re.compile(
    r"^(?:#{1,6}\s*)?(?:岗位职责|工作职责|职位描述|任职要求|岗位要求|职位要求|任职资格|加分项)\s*[:：]?\s*"
)
_METADATA = re.compile(
    r"^(?:(?:公司|公司名称|职位|岗位|岗位名称|职位名称|用工类型|薪资|薪资范围)\s*[:：]|工作地点|办公地点|工作地址)"
)
_QUALIFIED = re.compile(
    r"没有|未曾|从未|并未|尚未|未参与|未使用|未做过|不具备|暂无|仅了解|计划学习|准备学习|"
    r"\b(?:no experience|never|not yet|plan to learn)\b",
    re.I,
)
_IDENTIFIERS = re.compile(r"[a-z][a-z0-9]*(?:[.#-][a-z0-9]+)*[+#]*")


@dataclass(frozen=True)
class Evidence:
    path: str
    label: str
    text: str
    editable: bool = False


def _sources(content: ResumeContent) -> Iterator[Evidence]:
    for section, entries in (("projects", content.projects), ("internships", content.internships)):
        for i, entry in enumerate(entries):
            name = getattr(entry, "name", None) or getattr(entry, "company", None)
            label = name or f"{'项目' if section == 'projects' else '实习'} {i + 1}"
            for j, bullet in enumerate(entry.bullets):
                yield Evidence(
                    f"/{section}/{i}/bullets/{j}/text",
                    f"{label} · 第 {j + 1} 条",
                    bullet.text,
                    True,
                )
    for i, skill in enumerate(content.skills):
        yield Evidence(f"/skills/{i}/items", skill.category or f"技能 {i + 1}", skill.items)
    for i, edu in enumerate(content.education):
        label = edu.school or f"教育经历 {i + 1}"
        yield Evidence(f"/education/{i}/degree", label, edu.degree)
        for j, text in enumerate(edu.highlights):
            yield Evidence(f"/education/{i}/highlights/{j}", f"{label} · 第 {j + 1} 条", text)
    for i, award in enumerate(content.awards):
        for field in ("title", "detail"):
            yield Evidence(f"/awards/{i}/{field}", f"奖项 {i + 1}", getattr(award, field))


def topic_key_for_requirement(requirement: str) -> str | None:
    topic = normalize_topic(requirement)
    return topic.topic_key if topic else None


def _split_requirements(raw: str) -> list[str]:
    requirements: list[str] = []
    for line in re.split(r"[\n；;。]", raw):
        text = _HEADING.sub("", line.strip())
        text = re.sub(r"^(?:[-*•]|\d+[.)、）])\s*", "", text).strip()
        if not text or text.startswith("#") or _METADATA.match(text):
            continue
        requirements.extend(text[i : i + 600] for i in range(0, len(text), 600))
    return list(dict.fromkeys(requirements))


def _demo(requirements: list[str], evidence: list[Evidence]) -> list[JdDecision]:
    decisions = []
    for i, requirement in enumerate(requirements, 1):
        topic = normalize_topic(requirement)
        if not topic:
            continue
        for j, source in enumerate(evidence, 1):
            if normalize_topic(source.text) == topic:
                decisions.append(
                    JdDecision(requirement_id=i, status="matched", evidence_id=j, quote=source.text)
                )
                break
        else:
            decisions.append(
                JdDecision(
                    requirement_id=i,
                    status="real_gap",
                    reason=f"请结合真实经历准备「{topic.topic_label}」的具体案例。",
                )
            )
    return decisions


def _rewrite(source: Evidence, decision: JdDecision) -> str | None:
    text = decision.suggested_rewrite
    if not source.editable or not text or text == source.text or len(text) > 1600:
        return None
    if (
        has_edit_marker(text)
        or detect_fabricated_metrics(source.text, text)
        or adds_responsibility(source.text, text)
    ):
        return None
    known = set(_IDENTIFIERS.findall(source.text.casefold()))
    if known.issuperset(_IDENTIFIERS.findall(text.casefold())):
        return text
    return None


def _gap(
    requirement: str, reason: str, evidence: list[Evidence]
) -> JdClarificationItem | JdRealGapItem:
    # An existing experience on the same controlled topic is a lead, not
    # proof of the more specific requirement. Don't fabricate a rewrite.
    topic = normalize_topic(requirement)
    if topic is not None:
        for source in evidence:
            if not source.editable or _QUALIFIED.search(source.text):
                continue
            if normalize_topic(source.text) == topic:
                return JdClarificationItem(
                    jd_requirement=requirement,
                    section_path=source.path,
                    section_label=source.label,
                    current_resume_text=source.text,
                    evidence_quote=source.text,
                    reason=f"这条经历涉及「{topic.topic_label}」，还需核对是否涵盖岗位要求的具体场景。",
                )
    return JdRealGapItem(
        jd_requirement=requirement, topic_key=topic.topic_key if topic else None, advice=reason
    )


def _missing_context(requirement: str, source: Evidence, quote: str) -> str | None:
    """Keep the cited source visible when the quote only proves part of the job."""
    if source.path.startswith("/skills/") and re.search(
        r"经验|实战|生产环境|负责|主导|参与", requirement
    ):
        return "技能清单可以说明技术方向，具体实践还需要项目或实习经历佐证。"
    # Require all explicitly coordinated responsibilities in the cited excerpt.
    # Equivalent wording can still be confirmed by the user.
    duties = re.match(r"^(?:独立)?(?:负责|承担|主导|参与)(.+)", requirement)
    if duties:
        parts = re.split(r"以及|并且|与|和|及|、", duties[1])
        if len(parts) > 1 and any(
            part.strip().casefold() not in quote.casefold() for part in parts
        ):
            return "这项职责包含多项工作，当前引文未能逐项对应。请核对你实际参与的部分。"
    return None


def _cited_item(
    requirement: str, source: Evidence, row: JdDecision
) -> JdMatchedItem | JdClarificationItem:
    context = _missing_context(requirement, source, row.quote) if row.status == "matched" else None
    if row.status == "matched" and not context:
        return JdMatchedItem(
            jd_requirement=requirement,
            section_path=source.path,
            section_label=source.label,
            resume_evidence=row.quote,
        )
    return JdClarificationItem(
        jd_requirement=requirement,
        section_path=source.path,
        section_label=source.label,
        current_resume_text=source.text,
        evidence_quote=row.quote,
        suggested_rewrite=None if context else _rewrite(source, row),
        reason=context or row.reason,
    )


def _classify(
    requirement: str, rows: list[JdDecision], evidence: list[Evidence]
) -> JdMatchedItem | JdClarificationItem | JdRealGapItem | JdUnresolvedItem:
    def unresolved(reason: str) -> JdUnresolvedItem:
        return JdUnresolvedItem(jd_requirement=requirement, reason=reason)

    if len(rows) != 1:
        return unresolved("模型返回了重复判断，需核对。" if rows else "模型没有返回这一项的判断。")
    row = rows[0]
    if row.status == "uncertain":
        return unresolved(row.reason[:300] or "这项要求暂时无法判断。")
    if row.status == "real_gap":
        if not row.reason or row.quote or row.evidence_id is not None:
            return unresolved("缺口判断缺少说明或与引用的经历冲突。")
        return _gap(requirement, row.reason, evidence)
    if (
        not row.evidence_id
        or row.evidence_id > len(evidence)
        or not row.quote
        or row.quote not in evidence[row.evidence_id - 1].text
    ):
        return unresolved("未找到与引文一致的简历条目，请核对原文。")
    source = evidence[row.evidence_id - 1]
    if _QUALIFIED.search(source.text):
        return unresolved("引用的原文含否定或计划表述，请核对实际参与过的工作。")
    if row.status == "needs_clarification" and not row.reason:
        return unresolved("没有说明原文还缺少哪些信息。")
    return _cited_item(requirement, source, row)


def _assemble(
    requirements: list[str], evidence: list[Evidence], decisions: list[JdDecision], *, demo: bool
) -> JdMatchOutput:
    grouped: dict[int, list[JdDecision]] = defaultdict(list)
    for row in decisions:
        grouped[row.requirement_id].append(row)
    output = JdMatchOutput()
    for i, requirement in enumerate(requirements[:_MAX_REQUIREMENTS], 1):
        item = _classify(requirement, grouped[i], evidence)
        if isinstance(item, JdMatchedItem):
            output.matched.append(item)
        elif isinstance(item, JdClarificationItem):
            output.needs_clarification.append(item)
        elif isinstance(item, JdRealGapItem):
            output.real_gaps.append(item)
        else:
            output.unresolved.append(item)
    note = "演示模式，仅按关键词对照。" if demo else ""
    if not requirements:
        note += "未识别出岗位要求，请补充职责或任职条件。"
    if len(requirements) > _MAX_REQUIREMENTS:
        note += f"共 {len(requirements)} 项，仅对照前 {_MAX_REQUIREMENTS} 项。"
    output.summary_note = (
        f"{note}已有证据 {len(output.matched)} 项，需说明 {len(output.needs_clarification)} 项，"
        f"简历缺少证据 {len(output.real_gaps)} 项，待核对 {len(output.unresolved)} 项。"
        "仅依据当前简历与岗位描述，不代表或预测真实筛选/录用概率。"
    )
    return output


async def analyze_jd_match(
    content: ResumeContent, raw_jd_text: str, *, provider: LLMProvider | None = None
) -> JdMatchOutput:
    settings = get_settings()
    model_provider = provider or create_llm_provider(settings)
    demo = settings.llm_provider == "mock" and isinstance(model_provider, MockLLMProvider)
    evidence = [s for s in _sources(content) if s.text.strip() and not has_edit_marker(s.text)]
    requirements = _split_requirements(raw_jd_text)
    batch = requirements[:_MAX_REQUIREMENTS]
    if demo or not batch:
        decisions = _demo(batch, evidence)
    else:
        messages = build_jd_match_messages(
            [
                {"evidence_id": i, "label": s.label, "text": s.text}
                for i, s in enumerate(evidence, 1)
            ],
            [
                {"requirement_id": i, "text": r, "topic_key": topic_key_for_requirement(r)}
                for i, r in enumerate(batch, 1)
            ],
        )
        result = await model_provider.complete_structured(
            messages,
            response_model=JdDecisions,
            model=settings.llm_model_fast,
            temperature=0,
            max_retries=1,
        )
        decisions = result.decisions
    return _assemble(requirements, evidence, decisions, demo=demo)
