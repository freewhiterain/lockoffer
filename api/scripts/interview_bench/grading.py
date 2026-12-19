"""Exercise the same structured evaluator and follow-up guards as interview sessions."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from app.providers.llm import LLMProvider
from app.services.interview_engine.evaluation import (
    TurnEvalLLMResult,
    evaluate_answer_with_llm,
    grounded_strengths,
)
from scripts.interview_bench.suite import Case, Group


@dataclass
class Observation:
    score: int | None = None
    followups: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    quotes: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    error: str | None = None
    latencies_ms: list[int] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def row(self, group: Group, case: Case, run: int) -> dict[str, Any]:
        return dict(
            key=f"{group.id}/{case.id}",
            run=run,
            role=group.role,
            question=group.question,
            answer=case.answer,
            min_score=case.min_score,
            max_score=case.max_score,
            expect_followup=case.followup,
            reason=case.reason,
            **asdict(self),
        )


def _feedback(obs: Observation, result: TurnEvalLLMResult, answer: str) -> None:
    obs.score = result.score
    obs.quotes = result.strength_quotes
    obs.strengths = result.strengths
    obs.improvements = [line for line in result.improvements if line.strip()]
    kept = grounded_strengths(answer, result.score, result.strengths, result.strength_quotes)
    if len(kept) != len(obs.strengths) or len(kept) != len(obs.quotes):
        obs.issues.append("优点或引文未通过原话校验")
    if result.score >= 75 and not kept:
        obs.issues.append("高分缺少有效引文")
    if result.score < 75 and not obs.improvements:
        obs.issues.append("低分缺少模型改进建议")


def targets_gap(question: str, case: Case) -> bool:
    text = question.casefold()
    return any(term.casefold() in text for term in case.targets)


def _review(obs: Observation, case: Case) -> None:
    if obs.error:
        obs.issues.append("未取得有效终分")
    elif obs.score is not None and not case.min_score <= obs.score <= case.max_score:
        obs.issues.append("终分超出预期区间")
    if len(obs.followups) != int(case.followup):
        obs.issues.append("追问次数不符")
    if case.targets and obs.followups and not targets_gap(obs.followups[0], case):
        obs.issues.append("追问未命中缺口关键词，待复核")


async def _exchange(provider: LLMProvider, group: Group, case: Case, obs: Observation) -> None:
    history = []
    latest = case.answer
    while True:
        start = time.perf_counter()
        try:
            result = await evaluate_answer_with_llm(
                llm_provider=provider,
                question_text=group.question,
                answer_text=case.answer,
                rubric=[item.model_dump() for item in group.rubric],
                followups=history,
            )
        finally:
            obs.latencies_ms.append(round((time.perf_counter() - start) * 1000))
        if not result.needs_followup:
            _feedback(obs, result, "\n".join([case.answer, *obs.replies]))
            return
        question = result.next_question([group.question, *obs.followups], latest)
        if not question:
            # Production marks these grades provisional. Never evaluate an interim score.
            obs.error = "RejectedFollowup"
            return
        # A scripted correction must not rescue an unrelated question.
        latest = (
            case.reply
            if case.reply and not history and targets_gap(question, case)
            else "我不知道。"
        )
        obs.followups.append(question)
        obs.replies.append(latest)
        history.append({"question": question, "answer": latest})


async def grade(provider: LLMProvider, group: Group, case: Case) -> Observation:
    obs = Observation()
    try:
        await _exchange(provider, group, case, obs)
    except httpx.HTTPStatusError as exc:
        obs.error = f"HTTP {exc.response.status_code}"
    except (TimeoutError, httpx.HTTPError, ValueError) as exc:
        # Never include request headers, credentials or upstream error bodies.
        obs.error = type(exc).__name__
    _review(obs, case)
    return obs
