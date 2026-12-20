"""Build evaluation inputs independently of live ORM rows and voice playback."""

from __future__ import annotations

import asyncio
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import get_settings
from app.providers.llm import LLMProvider, OpenAICompatibleProvider, create_llm_provider
from app.services.interview_engine.assessment import (
    Band,
    Credit,
    Percent,
    resolve_score,
    rubric_schema,
)
from app.services.interview_engine.blueprint import contains_answer_hint
from app.services.interview_engine.rubric import usable_rubric
from app.services.interview_engine.turn_policy import (
    Finding,
    check_skipped_calculation,
    clarification,
    needs_verification,
    only_bonus_missing,
    resolve_band,
)
from app.services.interview_engine.turn_prompt import turn_messages


def supported_strengths(
    answer: str, score: int, comments: list[str], quotes: list[str]
) -> list[str]:
    """The interview report shows at most two supported claims."""
    return grounded_strengths(answer, score, comments, quotes)[:2]


def grounded_strengths(
    answer: str, score: int, comments: list[str], quotes: list[str]
) -> list[str]:
    """Keep only feedback backed by a literal excerpt of this attempt."""
    if score <= 10 or len(comments) != len(quotes):
        return []
    kept = []
    for comment, quote in zip(comments, quotes, strict=True):
        quote = quote.strip()
        if not comment.strip() or not 4 <= len(quote) <= 120 or quote not in answer:
            continue
        if len(_compact(quote)) < 4:
            continue
        kept.append(f"{comment.strip()}（原话「{quote}」）")
    return kept


class StrengthEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    quote: str
    comment: str


class _TurnFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    assessed_requirement: str | None = Field(default=None, max_length=240)
    missing_point: str | None = Field(default=None, max_length=200)
    needs_followup: bool
    followup_question: str | None = Field(max_length=300)
    evidence: list[StrengthEvidence]
    improvements: list[str]
    review_hint: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _read_legacy_feedback(cls, data: Any) -> Any:
        """Older providers may still return parallel arrays. Never guess an alignment."""
        if not isinstance(data, dict) or "evidence" in data or "strengths" not in data:
            return data
        values = data.copy()
        comments = values.pop("strengths")
        quotes = values.pop("strength_quotes", [])
        if not isinstance(comments, list) or not isinstance(quotes, list):
            raise ValueError("invalid feedback arrays")
        if len(comments) != len(quotes):
            quotes = [""] * len(comments)
        values["evidence"] = [
            {"quote": q, "comment": c} for q, c in zip(quotes, comments, strict=True)
        ]
        return values


class _OpenTurn(_TurnFeedback):
    finding: Finding | None = None
    score: Band


class _WeightedTurn(_TurnFeedback):
    score: list[Credit]


class TurnEvalLLMResult(_TurnFeedback):
    score: Percent

    @property
    def strengths(self) -> list[str]:
        return [item.comment for item in self.evidence]

    @property
    def strength_quotes(self) -> list[str]:
        return [item.quote for item in self.evidence]

    def next_question(self, asked: list[str], latest_answer: str) -> str | None:
        if not self.needs_followup or not self.followup_question:
            return None
        return checked_followup(self.followup_question, asked, latest_answer)


_FORMULA_CORRECTION = re.compile(
    r"(?:应(?:该)?[是为]|正确的?公式[是为:])"
    r".{1,40}(?:除以|乘以|[÷×]).{1,40}$"
)


def contains_followup_hint(question: str) -> bool:
    """Catch explicit corrections before a question, without banning arithmetic questions."""
    if contains_answer_hint(question):
        return True
    text = "".join(unicodedata.normalize("NFKC", question).split())
    # Only declarative lead-ins, not the question itself or the candidate's premise.
    for clause in re.split(r"[,。;!?]", text.partition("?")[0])[:-1]:
        if "你" in clause or clause.startswith(("如果", "假设", "为什么", "是否")):
            continue
        if _FORMULA_CORRECTION.search(clause):
            return True
    return False


def checked_followup(proposed: str, asked: list[str], latest_answer: str) -> str | None:
    """Apply the same stop and repetition rules to model, bank and offline questions."""
    if len(asked) >= 3 or _declines_followup(latest_answer):
        return None
    question = re.split(r"(?<=[?？])", proposed.strip(), maxsplit=1)[0]
    key = _question_key(question)
    if not key or contains_followup_hint(question) or any(key == _question_key(q) for q in asked):
        return None
    return question


def _question_key(question: str) -> str:
    # A change of salutation doesn't make a previously asked question new.
    text = _compact(question)
    return re.sub(r"^(?:请问(?:一下)?|再请问|我想问一下|那请问)", "", text)


def _resolve_score(
    decision: _OpenTurn | _WeightedTurn,
    rubric: list[dict[str, Any]],
    *,
    remaining: int,
    repeated: bool,
    previous: str,
) -> TurnEvalLLMResult:
    feedback = decision.model_dump(exclude={"score", "finding"})
    if isinstance(decision, _WeightedTurn):
        score = resolve_score(decision.score, rubric)
        if decision.needs_followup and only_bonus_missing(decision.score, rubric):
            feedback.update(
                needs_followup=False, followup_question=None, missing_point=None, improvements=[]
            )
        elif decision.needs_followup and all(mark == "无" for mark in decision.score):
            feedback.update(needs_followup=False, followup_question=None, evidence=[])
            if not decision.improvements:
                feedback["improvements"] = ["请先说明原题涉及的基本概念，再结合题目给出具体做法。"]
        return TurnEvalLLMResult(**feedback, score=score)
    missing = (decision.missing_point or "").strip().casefold() not in {
        "",
        "无",
        "null",
        "无缺口",
        "无缺失",
        "无缺项",
        "无遗漏",
        "不适用",
    }
    band = resolve_band(decision.score, decision.finding, missing)
    if not decision.needs_followup:
        question = clarification(
            band=band,
            finding=decision.finding,
            missing=missing,
            remaining=remaining,
            repeated=repeated,
            previous=previous,
        )
        if question:
            feedback.update(
                needs_followup=True,
                followup_question=question,
                evidence=[],
                improvements=[],
                review_hint=None,
            )
        elif band != decision.score and not decision.improvements:
            feedback.update(improvements=["请逐项对照题目条件，补充遗漏的步骤并复核最后的结论。"])
    return TurnEvalLLMResult(**feedback, score=resolve_score(band, []))


def _compact(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


_MOVE_ON = r"(?:咱们|我们)?请?(?:直接)?(?:换到?|进入|问|跳到)?下一题吧?"
_DECLINE = re.compile(
    rf"{_MOVE_ON}|请?(?:直接)?跳过(?:这道?题|本题|本次追问|这个问题)?吧?"
    r"|(?:这道?题|(?:剩下|余下)(?:的|这|那)?(?:一?[项栏位点]|部分)?)?"
    r"我?(?:真的|确实|完全|暂时|也|就)?"
    r"(?:不会|不知道|不清楚|不太清楚|没学过|想不起来|答不上来|跳过|不做判断"
    r"|不(?:想)?(?:继续)?(?:回?答|补充)(?:这道?题|本题)?)"
    rf"了?吧?(?:{_MOVE_ON}|请?跳过)?"
)


def _declines_followup(answer: str) -> bool:
    # Match the entire utterance. A candidate may discuss skipping a step in an algorithm.
    return _DECLINE.fullmatch(_compact(answer)) is not None


@dataclass(frozen=True)
class TurnGuidance:
    rubric: list[dict[str, Any]]
    followup_hints: list[str] | None
    reference_outline: str | None

    @classmethod
    def from_slot(cls, slot: dict[str, Any]) -> TurnGuidance:
        hints = slot.get("followup_hints")
        reference = slot.get("reference_outline")
        return cls(
            rubric=usable_rubric(slot.get("rubric")),
            followup_hints=hints if isinstance(hints, list) else None,
            reference_outline=str(reference) if reference else None,
        )


async def evaluate_answer_with_llm(
    *,
    question_text: str,
    answer_text: str,
    followups: list[dict[str, str]] | None = None,
    rubric: list[dict[str, Any]] | None = None,
    followup_hints: list[str] | None = None,
    reference_outline: str | None = None,
    llm_provider: LLMProvider | None = None,
) -> TurnEvalLLMResult:
    settings = get_settings()
    if llm_provider is None:
        if settings.llm_provider == "mock":
            raise RuntimeError("LLM evaluation is disabled for the mock provider")
        llm_provider = create_llm_provider()

    exchanges = followups or []
    remaining = max(0, 2 - len(exchanges))
    latest = exchanges[-1]["answer"] if exchanges else answer_text
    declined = _declines_followup(latest)
    if declined:
        remaining = 0
    criteria = usable_rubric(rubric)
    live_flash = False
    if isinstance(llm_provider, OpenAICompatibleProvider):
        live_flash = llm_provider.uses_live_flash(settings.llm_model_fast)
        if (
            live_flash
            and not criteria
            and not declined
            and needs_verification(question_text, followup=bool(exchanges))
        ):
            llm_provider = llm_provider.for_verification()
    messages = turn_messages(
        question_text=question_text,
        answer_text=answer_text,
        exchanges=exchanges,
        criteria=criteria,
        followup_hints=followup_hints,
        reference_outline=reference_outline,
        remaining=remaining,
        live_flash=live_flash,
    )
    decision = await asyncio.wait_for(
        llm_provider.complete_structured(
            messages,
            response_model=rubric_schema(_WeightedTurn, len(criteria), "score")
            if criteria
            else _OpenTurn,
            model=settings.llm_model_fast,
            temperature=0.0,
            max_retries=0,
        ),
        timeout=12.0,
    )
    repeated = bool(exchanges) and _compact(exchanges[-1]["answer"]) in {
        _compact(answer_text),
        *(_compact(f["answer"]) for f in exchanges[:-1]),
    }
    if declined and not criteria:
        decision.improvements, decision.review_hint = check_skipped_calculation(
            question_text, decision.improvements, decision.review_hint
        )
    return _resolve_score(
        decision,
        criteria,
        remaining=remaining,
        repeated=repeated,
        previous=exchanges[-1]["question"] if exchanges else "",
    )
