from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MemoryIssue, MemoryObservation, MemorySource, Resume
from app.providers.llm import LLMProvider
from app.services.memory_engine.gate import apply_evidence_gate
from app.services.memory_engine.inferencer import InferenceObservation, infer_all
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.projector import (
    ProjectionObservation,
    TopicProjection,
    project_memory,
)
from app.services.memory_engine.source import RELIABILITY_WEIGHTS
from app.services.memory_engine.taxonomy import TAXONOMY

ProgressCallback = Callable[[int], Awaitable[None]]


def inference_observation(row: MemoryObservation, source: MemorySource) -> InferenceObservation:
    return InferenceObservation(
        id=row.id,
        source_id=source.ref_id,
        source_order=row.source_order,
        topic_key=row.topic_key,
        observed_at=row.observed_at,
        source_type=source.source_type,
        reliability=source.reliability,
        score_normalized=row.score_normalized,
        difficulty_level=row.difficulty_level,
        weight_fraction=row.weight_fraction,
        observation_type=row.observation_type,
    )


def infer_topics(
    observations: list[InferenceObservation], *, as_of: datetime
) -> dict[str, TopicProjection]:
    """Use one projection for read-time decay and persisted rebuilds."""
    inferred = infer_all(observations, as_of=as_of)
    topic_keys = {row.topic_key for row in observations}
    topic_keys.update(key for key, state in inferred.items() if state.mu != 0.0)
    return {
        key: TopicProjection(
            state=inferred[key],
            gate=apply_evidence_gate(
                topic_key=key, state=inferred[key], observations=observations, as_of=as_of
            ),
        )
        for key in sorted(topic_keys)
        if key in TAXONOMY
    }


async def recompute_user_memory(
    db: AsyncSession,
    *,
    user_id: UUID,
    as_of: datetime | None = None,
    provider: LLMProvider | None = None,
    progress_callback: ProgressCallback | None = None,
) -> dict[str, int]:
    """Rebuild one user's observed memory and deterministic graph projection."""
    # A later rebuild must read sources after the previous projection commits,
    # including when one of the writers is an audio review.
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"memory-rebuild:{user_id}", 0)))
    )
    computed_at = as_of or datetime.now(UTC)
    if computed_at.tzinfo is None or computed_at.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")

    sources = list(
        (
            await db.scalars(
                select(MemorySource)
                .where(
                    MemorySource.user_id == user_id,
                    MemorySource.is_superseded.is_(False),
                )
                .order_by(MemorySource.occurred_at, MemorySource.id)
            )
        ).all()
    )
    supported_sources = [source for source in sources if source.source_type in RELIABILITY_WEIGHTS]
    source_by_id = {source.id: source for source in supported_sources}
    observed_rows: list[MemoryObservation] = []
    for index, source in enumerate(supported_sources):
        observed_rows.extend(await observe_source(db, source, provider=provider))
        if progress_callback is not None:
            progress = 5 + round(70 * (index + 1) / max(1, len(supported_sources)))
            await progress_callback(min(80, progress))
    await db.flush()

    inference_observations = [
        inference_observation(row, source_by_id[row.source_id])
        for row in observed_rows
        if row.source_id in source_by_id
    ]
    topic_projections = infer_topics(inference_observations, as_of=computed_at)
    projection_observations = [
        ProjectionObservation(
            id=str(row.id),
            source_id=str(row.source_id),
            ref_id=str(source_by_id[row.source_id].ref_id),
            topic_key=row.topic_key,
            source_type=source_by_id[row.source_id].source_type,
            observation_type=row.observation_type,
            score_normalized=row.score_normalized,
            quote=row.quote,
            source_order=row.source_order,
        )
        for row in observed_rows
        if row.source_id in source_by_id
    ]
    source_id_by_observation_id = {str(row.id): row.source_id for row in observed_rows}
    jd_topic_keys = {
        observation.topic_key
        for observation in projection_observations
        if observation.source_type == "jd_target"
        and observation.observation_type == "jd_requirement"
    }

    primary_resume_ids = set(
        (
            await db.scalars(
                select(Resume.id).where(
                    Resume.user_id == user_id,
                    Resume.is_primary.is_(True),
                )
            )
        ).all()
    )
    primary_resume_topic_keys = {
        observation.topic_key
        for observation in projection_observations
        if observation.source_type == "resume_claim"
        and observation.observation_type == "resume_claim"
        and source_by_id[source_id_by_observation_id[observation.id]].ref_id in primary_resume_ids
    }

    if progress_callback is not None:
        await progress_callback(90)

    await project_memory(
        db,
        user_id=user_id,
        topics=topic_projections,
        observations=projection_observations,
        jd_topic_keys=jd_topic_keys,
        primary_resume_topic_keys=primary_resume_topic_keys,
        has_primary_resume=bool(primary_resume_ids),
    )
    if progress_callback is not None:
        await progress_callback(98)

    return {
        "active_sources": len(sources),
        "observations": len(observed_rows),
        "topics": len(topic_projections),
        "active_issues": int(
            await db.scalar(
                select(func.count(MemoryIssue.id)).where(
                    MemoryIssue.user_id == user_id,
                    MemoryIssue.status.in_(("open", "recurred")),
                )
            )
            or 0
        ),
    }
