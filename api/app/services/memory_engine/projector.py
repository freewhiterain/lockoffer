from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KnowledgeEdge, KnowledgeState, MemoryIssue
from app.services.memory_engine.corrections import (
    extract_correction_note,
    public_evidence_ids,
    replace_correction_note,
)
from app.services.memory_engine.gate import GateResult, GateStatus
from app.services.memory_engine.inferencer import InferenceState
from app.services.memory_engine.taxonomy import TAXONOMY, topic_mentions

_CLAUSE = re.compile(r"[\n\r，,。；;！!？?]|但是?|而非|不过|仅仅?|只是|了解|接触过")
_PROFICIENCY = re.compile(r"精通|熟练|深入掌握|专家级")
_QUALIFIED = re.compile(
    r"不(?!仅|但)|未|无(?:法|需)|非(?!常)|没|欠缺|尚缺|缺乏|希望|计划|目标|期望|争取|努力|学习|有待|需要|想要"
)
_ISSUE_STATUS_ACTIVE = frozenset({"open", "recurred"})


@dataclass(frozen=True, slots=True)
class ProjectionObservation:
    id: str
    source_id: str
    ref_id: str
    topic_key: str
    source_type: str
    observation_type: str
    score_normalized: float | None
    quote: str
    source_order: int | None = None


@dataclass(frozen=True, slots=True)
class TopicProjection:
    state: InferenceState
    gate: GateResult


@dataclass(frozen=True, slots=True)
class _IssueCandidate:
    issue_key: str
    issue_type: str
    topic_key: str
    title: str
    severity: str
    evidence_ids: tuple[str, ...]


def _stable_issue_key(
    user_id: UUID,
    issue_type: str,
    topic_key: str,
    scope: str = "",
) -> str:
    canonical = f"{user_id}:{issue_type}:{topic_key}:{scope}"
    digest = sha256(canonical.encode("utf-8")).hexdigest()
    return f"memory:{issue_type}:{digest}"


def _candidate(
    *,
    user_id: UUID,
    issue_type: str,
    topic_key: str,
    title_suffix: str,
    severity: str,
    evidence: Sequence[ProjectionObservation],
    scope: str = "",
) -> _IssueCandidate:
    topic = TAXONOMY[topic_key]
    return _IssueCandidate(
        issue_key=_stable_issue_key(user_id, issue_type, topic_key, scope),
        issue_type=issue_type,
        topic_key=topic_key,
        title=f"{topic.topic_label}{title_suffix}",
        severity=severity,
        evidence_ids=tuple(sorted({str(observation.id) for observation in evidence})),
    )


def _high_claim(quote: str, topic_key: str) -> bool:
    """Require an explicit, unqualified claim in the skill's own clause."""
    for clause in _CLAUSE.split(quote):
        if not _PROFICIENCY.search(clause) or _QUALIFIED.search(clause):
            continue
        if any(m.topic.topic_key == topic_key for m in topic_mentions(clause)):
            return True
    return False


def _topic_issues(
    *,
    user_id: UUID,
    topic_key: str,
    status: GateStatus,
    evidence: Sequence[ProjectionObservation],
    jd_target: bool,
    missing_from_resume: bool,
) -> Iterator[_IssueCandidate]:
    assessments = [
        item
        for item in evidence
        if item.source_type in {"real_interview", "mock_interview"}
        and item.observation_type == "answer_eval"
    ]
    if status == "mastered" and missing_from_resume:
        yield _candidate(
            user_id=user_id,
            issue_type="resume_underclaim",
            topic_key=topic_key,
            title_suffix="已熟练掌握，可补充到主简历",
            severity="low",
            evidence=assessments,
        )
    if status not in {"gap", "at_risk"}:
        return

    if jd_target:
        requirements = [
            item
            for item in evidence
            if item.source_type == "jd_target" and item.observation_type == "jd_requirement"
        ]
        yield _candidate(
            user_id=user_id,
            issue_type="knowledge_gap",
            topic_key=topic_key,
            title_suffix="存在待补足的知识缺口",
            severity="high" if status == "gap" else "medium",
            evidence=[*requirements, *assessments],
        )

    claims = [
        item
        for item in evidence
        if item.source_type == "resume_claim"
        and item.observation_type == "resume_claim"
        and _high_claim(item.quote, topic_key)
    ]
    if claims:
        yield _candidate(
            user_id=user_id,
            issue_type="resume_overclaim",
            topic_key=topic_key,
            title_suffix="的简历表述高于面试证据",
            severity="high",
            evidence=[*claims, *assessments],
        )


# Within one verified project question, reserve two decimal places for its
# follow-up position. Answer grades use their own, independent order.
FOLLOWUP_STRIDE = 100


def _story_issues(
    user_id: UUID, observations: Sequence[ProjectionObservation]
) -> Iterator[_IssueCandidate]:
    groups: dict[tuple[str, str, int], list[ProjectionObservation]] = defaultdict(list)
    for item in observations:
        if (
            item.source_type in {"real_interview", "mock_interview"}
            and item.observation_type == "experience_clarity"
            and item.source_order is not None
        ):
            turn, index = divmod(item.source_order, FOLLOWUP_STRIDE)
            if turn >= 0 and 1 <= index <= 12:
                groups[(item.source_id, item.ref_id, turn)].append(item)
    for (_, ref_id, turn), group in groups.items():
        if len(group) < 2:
            continue
        left, right = sorted(group, key=lambda row: row.source_order or 0)[-2:]
        if not _consecutive_struggles(left, right):
            continue
        yield _candidate(
            user_id=user_id,
            issue_type="story_unclear",
            topic_key=right.topic_key,
            title_suffix="的项目经历需要补充细节",
            severity="medium",
            evidence=[left, right],
            scope=f"{ref_id}:{turn}",
        )


def _consecutive_struggles(left: ProjectionObservation, right: ProjectionObservation) -> bool:
    return (
        left.id != right.id
        and left.quote.strip() != right.quote.strip()
        and left.source_order is not None
        and right.source_order == left.source_order + 1
        and all(
            row.score_normalized is not None and row.score_normalized < 0.6 for row in (left, right)
        )
    )


def _build_issue_candidates(
    *,
    user_id: UUID,
    topics: Mapping[str, TopicProjection],
    observations: Sequence[ProjectionObservation],
    jd_topic_keys: set[str] | frozenset[str],
    primary_resume_topic_keys: set[str] | frozenset[str],
    has_primary_resume: bool,
) -> dict[str, _IssueCandidate]:
    by_topic: dict[str, list[ProjectionObservation]] = defaultdict(list)
    for observation in observations:
        if observation.topic_key not in TAXONOMY:
            raise ValueError(f"unknown memory topic: {observation.topic_key}")
        by_topic[observation.topic_key].append(observation)

    candidates: dict[str, _IssueCandidate] = {}
    for topic_key, projection in topics.items():
        if topic_key not in TAXONOMY:
            raise ValueError(f"unknown memory topic: {topic_key}")
        issues = _topic_issues(
            user_id=user_id,
            topic_key=topic_key,
            status=projection.gate.status,
            evidence=by_topic.get(topic_key, []),
            jd_target=topic_key in jd_topic_keys,
            missing_from_resume=has_primary_resume and topic_key not in primary_resume_topic_keys,
        )
        for issue in issues:
            candidates[issue.issue_key] = issue

    for issue in _story_issues(user_id, observations):
        candidates[issue.issue_key] = issue
    return candidates


def _build_edges(
    user_id: UUID,
    topics: Mapping[str, TopicProjection],
    observations: Sequence[ProjectionObservation],
) -> list[KnowledgeEdge]:
    edge_specs: dict[tuple[str, str, str], float] = {}
    for topic_key in topics:
        topic = TAXONOMY[topic_key]
        edge_specs[(topic.domain_group, topic_key, "contains")] = 1.0

    topics_by_source: dict[str, set[str]] = defaultdict(set)
    for observation in observations:
        if observation.topic_key in topics:
            topics_by_source[observation.source_id].add(observation.topic_key)
    for topic_keys in topics_by_source.values():
        for source_key, target_key in combinations(sorted(topic_keys), 2):
            edge_specs[(source_key, target_key, "co_occurs")] = 1.0

    return [
        KnowledgeEdge(
            user_id=user_id,
            source_key=source_key,
            target_key=target_key,
            edge_type=edge_type,
            weight=weight,
        )
        for (source_key, target_key, edge_type), weight in sorted(edge_specs.items())
    ]


def state_values(topic_key: str, projection: TopicProjection) -> dict[str, object]:
    topic = TAXONOMY[topic_key]
    return {
        "topic_label": topic.topic_label,
        "domain_group": topic.domain_group,
        "mu": projection.state.mu,
        "variance": projection.state.variance,
        "stability_days": projection.state.stability_days,
        "mastery_score": projection.state.mastery_score,
        "status": projection.gate.status,
        "prob_below_threshold": projection.gate.probability_below_threshold,
        "direct_question_count_180d": projection.gate.direct_weight,
        "spans_multiple_days": projection.gate.distinct_days >= 2,
        "last_assessed_at": projection.state.last_assessed_at,
        "next_review_at": projection.gate.next_review_at,
    }


async def _reconcile_states(
    db: AsyncSession, user_id: UUID, topics: Mapping[str, TopicProjection]
) -> None:
    existing_states = list(
        (await db.scalars(select(KnowledgeState).where(KnowledgeState.user_id == user_id))).all()
    )
    states_by_topic = {item.topic_key: item for item in existing_states}
    for topic_key in set(states_by_topic) - set(topics):
        await db.delete(states_by_topic[topic_key])
    for topic_key, projection in topics.items():
        values = state_values(topic_key, projection)
        row = states_by_topic.get(topic_key)
        if row is None:
            db.add(KnowledgeState(user_id=user_id, topic_key=topic_key, **values))
        else:
            for field, value in values.items():
                setattr(row, field, value)


async def _replace_edges(
    db: AsyncSession,
    user_id: UUID,
    topics: Mapping[str, TopicProjection],
    observations: Sequence[ProjectionObservation],
) -> None:
    existing_edges = list(
        (await db.scalars(select(KnowledgeEdge).where(KnowledgeEdge.user_id == user_id))).all()
    )
    for edge in existing_edges:
        await db.delete(edge)
    for edge in _build_edges(user_id, topics, observations):
        db.add(edge)


async def _reconcile_issues(
    db: AsyncSession,
    user_id: UUID,
    candidates: Mapping[str, _IssueCandidate],
    active_evidence_ids: set[str],
) -> None:
    existing_issues = list(
        (await db.scalars(select(MemoryIssue).where(MemoryIssue.user_id == user_id))).all()
    )
    issues_by_key = {issue.issue_key: issue for issue in existing_issues}
    for issue_key, candidate in candidates.items():
        issue = issues_by_key.get(issue_key)
        if issue is None:
            db.add(
                MemoryIssue(
                    issue_key=candidate.issue_key,
                    user_id=user_id,
                    issue_type=candidate.issue_type,
                    topic_key=candidate.topic_key,
                    title=candidate.title,
                    evidence_ids=list(candidate.evidence_ids),
                    severity=candidate.severity,
                    status="open",
                )
            )
            continue
        if issue.status != "dismissed":
            if issue.status == "resolved":
                issue.status = "recurred"
            elif issue.status not in _ISSUE_STATUS_ACTIVE:
                issue.status = "open"
        issue.title = candidate.title
        issue.evidence_ids = replace_correction_note(
            list(candidate.evidence_ids),
            extract_correction_note(issue.evidence_ids),
        )
        issue.severity = candidate.severity

    for issue in existing_issues:
        if issue.issue_key in candidates:
            continue
        if issue.status in _ISSUE_STATUS_ACTIVE:
            issue.status = "resolved"
        # Historical issues may outlive a deleted source or a superseded version.
        issue.evidence_ids = replace_correction_note(
            [key for key in public_evidence_ids(issue.evidence_ids) if key in active_evidence_ids],
            extract_correction_note(issue.evidence_ids),
        )


async def project_memory(
    db: AsyncSession,
    *,
    user_id: UUID,
    topics: Mapping[str, TopicProjection],
    observations: Sequence[ProjectionObservation],
    jd_topic_keys: set[str] | frozenset[str],
    primary_resume_topic_keys: set[str] | frozenset[str] = frozenset(),
    has_primary_resume: bool = False,
) -> None:
    """Replace one user's derived graph and reconcile their stable issue states."""
    if not set(jd_topic_keys).issubset(TAXONOMY):
        raise ValueError("jd_topic_keys must use controlled memory topics")
    if not set(primary_resume_topic_keys).issubset(TAXONOMY):
        raise ValueError("primary_resume_topic_keys must use controlled memory topics")
    candidates = _build_issue_candidates(
        user_id=user_id,
        topics=topics,
        observations=observations,
        jd_topic_keys=jd_topic_keys,
        primary_resume_topic_keys=primary_resume_topic_keys,
        has_primary_resume=has_primary_resume,
    )

    await _reconcile_states(db, user_id, topics)
    await _replace_edges(db, user_id, topics, observations)
    await _reconcile_issues(db, user_id, candidates, {str(item.id) for item in observations})
    await db.flush()
