from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

from app.core.config import get_settings
from app.providers.llm import LLMProvider, MockLLMProvider, create_llm_provider
from app.schemas.resume import ResumeContent
from app.schemas.resume_ai import ResumeAiReviewOutput, ResumeAiSuggestionDraft
from app.services.resume_ai.guards import (
    build_resume_review_messages,
    detect_fabricated_metrics,
    find_evidence_quote,
    normalize_bullet_path,
    sanitize_fabricated_metrics,
)


@dataclass(frozen=True)
class ValidatedResumeSuggestion:
    draft: ResumeAiSuggestionDraft
    section_path: str
    evidence_source: dict[str, Any]


def collect_resume_evidence(content: ResumeContent) -> dict[str, str]:
    sources: dict[str, str] = {}
    for section in ("internships", "projects"):
        for entry_index, entry in enumerate(getattr(content, section)):
            for bullet_index, bullet in enumerate(entry.bullets):
                if bullet.text:
                    path = f"/{section}/{entry_index}/bullets/{bullet_index}/text"
                    sources[path] = bullet.text
    return sources


def _mock_review(
    content: ResumeContent,
    *,
    mode: str,
    section_path: str | None,
) -> ResumeAiReviewOutput:
    evidence = collect_resume_evidence(content)
    if mode == "rewrite_bullet":
        candidates = [normalize_bullet_path(section_path or "")]
    else:
        candidates = list(evidence)
    suggestions: list[ResumeAiSuggestionDraft] = []
    for path in candidates:
        original = evidence.get(path)
        if not original:
            continue
        if any(character.isdigit() for character in original):
            suggested = original
            suggestion_type = "rewrite"
            reason = "演示模式不会推测新事实；请配置可用的 LLM 以获得表达改写。"
        else:
            suggested = f"{original.rstrip('。')}（[请核实补充：具体指标]）"
            suggestion_type = "metric_missing"
            reason = "原句没有可核实的量化结果，演示建议保留原意并留出补充位置。"
        suggestions.append(
            ResumeAiSuggestionDraft(
                section_path=path,
                suggestion_type=suggestion_type,
                original_text=original,
                suggested_text=suggested,
                reason=reason,
                evidence_quote=original,
            )
        )
        if mode == "one_issue":
            break
        if mode == "rewrite_bullet":
            break
        if len(suggestions) >= 20:
            break
    return ResumeAiReviewOutput(
        summary_note="演示建议只引用已有经历，不会自动写入简历。",
        suggestions=suggestions,
    )


def _suggestion_target(
    draft: ResumeAiSuggestionDraft,
    resume_evidence: dict[str, str],
) -> tuple[str, str] | None:
    """Prefer the cited bullet, then fall back to the first matching resume excerpt."""
    original = draft.original_text.strip()
    try:
        path = normalize_bullet_path(draft.section_path)
    except ValueError:
        pass
    else:
        text = resume_evidence.get(path)
        if text is not None and text.strip() == original:
            return path, text
    for path, text in resume_evidence.items():
        if original and original in text:
            return path, text
    return None


def _validated_suggestion(
    draft: ResumeAiSuggestionDraft,
    *,
    path: str,
    original: str,
    source_id: str,
    reference_texts: list[str],
    fabricated: bool,
) -> ValidatedResumeSuggestion:
    suggestion_type = draft.suggestion_type
    suggested_text = draft.suggested_text
    reason = draft.reason
    if fabricated:
        suggested_text = sanitize_fabricated_metrics(original, suggested_text, reference_texts)
        suggestion_type = "metric_missing"
        reason = f"{reason} 已将缺少来源依据的量化指标替换为待补充占位符。"
    elif suggestion_type == "metric_missing" and "[请核实补充：具体指标]" not in suggested_text:
        suggested_text = f"{suggested_text.rstrip('。')}（[请核实补充：具体指标]）"
    if source_id.startswith("/"):
        source = {"type": "resume", "section_path": source_id}
    else:
        source = {"type": "library", **_library_source_metadata(source_id)}
    validated = draft.model_copy(
        update={
            "section_path": path,
            "original_text": original,
            "suggested_text": suggested_text,
            "suggestion_type": suggestion_type,
            "reason": reason,
        }
    )
    return ValidatedResumeSuggestion(
        draft=validated,
        section_path=path,
        evidence_source={**source, "quote": draft.evidence_quote},
    )


def _validate_candidates(
    output: ResumeAiReviewOutput,
    *,
    content: ResumeContent,
    source_texts: dict[str, str],
    fallback: bool,
) -> tuple[list[ValidatedResumeSuggestion], list[ResumeAiSuggestionDraft]]:
    resume_evidence = collect_resume_evidence(content)
    source_map = {**resume_evidence, **source_texts}
    reference_texts = list(source_map.values())
    accepted: list[ValidatedResumeSuggestion] = []
    needs_retry: list[ResumeAiSuggestionDraft] = []
    for draft in output.suggestions:
        target = _suggestion_target(draft, resume_evidence)
        if target is None:
            continue
        source_id = find_evidence_quote(draft.evidence_quote, source_map)
        if not source_id:
            continue
        path, original = target
        fabricated = bool(
            detect_fabricated_metrics(original, draft.suggested_text, reference_texts)
        )
        if fabricated and not fallback:
            needs_retry.append(draft)
            continue
        accepted.append(
            _validated_suggestion(
                draft,
                path=path,
                original=original,
                source_id=source_id,
                reference_texts=reference_texts,
                fabricated=fabricated,
            )
        )
    return accepted, needs_retry


def _library_source_metadata(source_id: str) -> dict[str, str]:
    document_id, title, chunk_id = source_id.removeprefix("library:").split(":", maxsplit=2)
    return {
        "document_id": document_id,
        "document_title": unquote(title),
        "chunk_id": chunk_id,
    }


async def generate_resume_review(
    content: ResumeContent,
    *,
    mode: str,
    section_path: str | None,
    instruction: str,
    style: str,
    source_texts: dict[str, str],
    provider: LLMProvider | None = None,
) -> tuple[ResumeAiReviewOutput, list[ValidatedResumeSuggestion]]:
    settings = get_settings()
    model_provider = provider or create_llm_provider(settings)
    if settings.llm_provider == "mock" and isinstance(model_provider, MockLLMProvider):
        output = _mock_review(content, mode=mode, section_path=section_path)
        validated, _ = _validate_candidates(
            output, content=content, source_texts=source_texts, fallback=True
        )
        return output, validated

    evidence_map = collect_resume_evidence(content)
    resume_text = "\n".join(f"[{path}] {text}" for path, text in evidence_map.items())
    references_text = "\n".join(source_texts.values())
    system_message, user_message = build_resume_review_messages(
        resume_text,
        references_text,
        instruction=instruction,
        mode=mode,
        style=style,
    )
    messages = [system_message, user_message]
    if mode == "rewrite_bullet" and section_path:
        messages.append(
            {
                "role": "user",
                "content": (
                    f"只重写这一条经历，section_path={normalize_bullet_path(section_path)}。"
                ),
            }
        )
    output = await model_provider.complete_structured(
        messages,
        response_model=ResumeAiReviewOutput,
        model=settings.llm_model_fast,
        temperature=0.1,
    )
    accepted, retry = _validate_candidates(
        output, content=content, source_texts=source_texts, fallback=False
    )
    if retry:
        correction = {
            "role": "user",
            "content": (
                "上次输出包含无法在来源中验证的量化指标。请重新输出完整 JSON，删除或改为"
                "[请核实补充：具体指标]，并确保 evidence_quote 逐字来自材料。违规输出摘要："
                + json.dumps([item.model_dump(mode="json") for item in retry], ensure_ascii=False)
            ),
        }
        output = await model_provider.complete_structured(
            [*messages, correction],
            response_model=ResumeAiReviewOutput,
            model=settings.llm_model_fast,
            temperature=0.0,
        )
        accepted, _ = _validate_candidates(
            output, content=content, source_texts=source_texts, fallback=True
        )
    if mode == "one_issue":
        accepted = accepted[:1]
    elif mode == "rewrite_bullet":
        accepted = accepted[:1]
    return output, accepted
