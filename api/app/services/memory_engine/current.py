"""Compute a read-only view of knowledge from observations already on file."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models import KnowledgeEdge, KnowledgeState, MemoryObservation, MemorySource
from app.services.memory_engine.projector import state_values
from app.services.memory_engine.recompute import infer_topics, inference_observation
from app.services.memory_engine.source import RELIABILITY_WEIGHTS
from app.services.memory_engine.taxonomy import TAXONOMY


def current_observations(
    user_id: UUID, as_of: datetime
) -> Select[tuple[MemoryObservation, MemorySource]]:
    """Choose the latest batch for each active source before filtering by answer date."""
    obs, source = MemoryObservation, MemorySource
    rank = func.row_number().over(
        partition_by=obs.source_id,
        order_by=(
            obs.created_at.desc(),
            obs.observer_version.desc(),
            obs.input_hash.desc().nulls_last(),
        ),
    )
    batches = (
        select(obs.source_id, obs.observer_version, obs.input_hash, rank.label("rank"))
        .where(obs.user_id == user_id)
        .subquery()
    )
    # A batch can include several turns, topics and retries at different times.
    return (
        select(obs, source)
        .join(source, source.id == obs.source_id)
        .join(
            batches,
            and_(
                batches.c.rank == 1,
                batches.c.source_id == obs.source_id,
                batches.c.observer_version == obs.observer_version,
                batches.c.input_hash.is_not_distinct_from(obs.input_hash),
            ),
        )
        .where(
            obs.user_id == user_id,
            source.user_id == user_id,
            source.is_superseded.is_(False),
            source.source_type.in_(RELIABILITY_WEIGHTS),
            obs.observed_at <= as_of,
        )
    )


async def current_states(
    db: AsyncSession, *, user_id: UUID, as_of: datetime
) -> list[KnowledgeState]:
    """Replay active observations at the requested time without updating the projection."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")

    # Only manual and seed states lack a projector-created containment edge.
    # Never resurrect a projected topic after deletion of its last observation.
    projected = select(KnowledgeEdge.id).where(
        KnowledgeEdge.user_id == user_id,
        KnowledgeEdge.edge_type == "contains",
        KnowledgeEdge.target_key == KnowledgeState.topic_key,
    )
    legacy = await db.execute(
        select(KnowledgeState.__table__).where(
            KnowledgeState.user_id == user_id, ~projected.exists()
        )
    )
    states = {row["topic_key"]: KnowledgeState(**row) for row in legacy.mappings()}
    obs, source = MemoryObservation, MemorySource
    rows = await db.execute(
        current_observations(user_id, as_of)
        .where(obs.observer_version != "demo-v1")
        .options(
            load_only(
                obs.id,
                obs.input_hash,
                obs.source_order,
                obs.topic_key,
                obs.observed_at,
                obs.score_normalized,
                obs.difficulty_level,
                obs.weight_fraction,
                obs.observation_type,
            ),
            load_only(source.ref_id, source.source_type, source.reliability),
        )
    )
    observations = [
        inference_observation(row, origin)
        for row, origin in rows
        if row.topic_key in TAXONOMY and (row.input_hash is not None or row.topic_key not in states)
    ]
    for key, projection in infer_topics(observations, as_of=as_of).items():
        states[key] = KnowledgeState(
            user_id=user_id, topic_key=key, **state_values(key, projection)
        )
    return sorted(states.values(), key=lambda item: (item.domain_group, item.topic_key))
