from uuid import UUID

from sqlalchemy import Boolean, DateTime, Float, Integer, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base
from app.models.career import Application, InterviewSchedule, JobDescription
from app.models.jobs import AsyncJob
from app.models.memory import (
    KnowledgeEdge,
    KnowledgeState,
    MemoryIssue,
    MemoryObservation,
    MemorySource,
)
from app.models.resumes import Resume, ResumeAiSuggestion, ResumeRevision
from app.models.users import User


def _assert_common_columns(model) -> None:
    table = model.__table__
    assert table.c.id.primary_key is True
    assert isinstance(table.c.id.type, Uuid)
    generated_id = table.c.id.default.arg(None)
    assert isinstance(generated_id, UUID)
    assert generated_id.version == 4
    for name in ("created_at", "updated_at"):
        column = table.c[name]
        assert isinstance(column.type, DateTime)
        assert column.type.timezone is True
        assert column.nullable is False
        assert column.server_default is not None


def _assert_foreign_key(column, target: str, ondelete: str | None = None) -> None:
    assert len(column.foreign_keys) == 1
    foreign_key = next(iter(column.foreign_keys))
    assert foreign_key.target_fullname == target
    assert foreign_key.ondelete == ondelete


def test_memory_sources_match_documented_schema() -> None:
    table = MemorySource.__table__
    assert set(table.c.keys()) == {
        "id",
        "source_key",
        "user_id",
        "source_type",
        "ref_id",
        "version",
        "reliability",
        "occurred_at",
        "content_text",
        "is_superseded",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(MemorySource)
    assert table.c.source_key.type.length == 128
    assert table.c.source_key.unique is True
    assert table.c.source_key.nullable is False
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert table.c.source_type.type.length == 30
    assert table.c.ref_id.index is True
    assert table.c.ref_id.nullable is False
    assert table.c.version.server_default.arg.text == "1"
    assert isinstance(table.c.reliability.type, Float)
    assert isinstance(table.c.occurred_at.type, DateTime)
    assert table.c.occurred_at.type.timezone is True
    assert isinstance(table.c.content_text.type, Text)
    assert table.c.is_superseded.server_default.arg.text == "false"


def test_memory_observations_keep_verifiable_source_and_indexes() -> None:
    table = MemoryObservation.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "source_id",
        "source_order",
        "input_hash",
        "observer_version",
        "topic_key",
        "topic_label",
        "domain_group",
        "observation_type",
        "score_normalized",
        "difficulty_level",
        "weight_fraction",
        "quote",
        "observed_at",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(MemoryObservation)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    _assert_foreign_key(table.c.source_id, "memory_sources.id", "CASCADE")
    assert isinstance(table.c.source_order.type, Integer)
    assert table.c.source_order.nullable is True
    assert table.c.input_hash.type.length == 64
    assert table.c.input_hash.index is True
    assert table.c.observer_version.type.length == 20
    assert table.c.topic_key.type.length == 80
    assert table.c.topic_key.index is True
    assert table.c.topic_label.type.length == 80
    assert table.c.domain_group.type.length == 60
    assert table.c.observation_type.type.length == 30
    assert isinstance(table.c.score_normalized.type, Float)
    assert table.c.score_normalized.nullable is True
    assert table.c.difficulty_level.server_default.arg.text == "2"
    assert table.c.weight_fraction.server_default.arg.text == "1.0"
    assert isinstance(table.c.quote.type, Text)
    assert table.c.quote.nullable is False
    assert table.c.observed_at.type.timezone is True


def test_knowledge_states_use_one_unique_row_per_user_topic() -> None:
    table = KnowledgeState.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "topic_key",
        "topic_label",
        "domain_group",
        "mu",
        "variance",
        "stability_days",
        "mastery_score",
        "status",
        "prob_below_threshold",
        "direct_question_count_180d",
        "spans_multiple_days",
        "last_assessed_at",
        "next_review_at",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(KnowledgeState)
    _assert_foreign_key(table.c.user_id, "users.id")
    unique_pairs = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("user_id", "topic_key") in unique_pairs
    assert table.c.topic_key.type.length == 80
    assert table.c.topic_label.type.length == 80
    assert table.c.domain_group.type.length == 60
    for name in (
        "mu",
        "variance",
        "stability_days",
        "prob_below_threshold",
        "direct_question_count_180d",
    ):
        assert isinstance(table.c[name].type, Float)
    assert table.c.mu.server_default.arg.text == "0.0"
    assert table.c.variance.server_default.arg.text == "1.0"
    assert table.c.stability_days.server_default.arg.text == "90.0"
    assert isinstance(table.c.mastery_score.type, Integer)
    assert table.c.status.type.length == 24
    assert table.c.direct_question_count_180d.server_default.arg.text == "0"
    assert isinstance(table.c.spans_multiple_days.type, Boolean)
    assert table.c.spans_multiple_days.server_default.arg.text == "false"
    for name in ("last_assessed_at", "next_review_at"):
        assert table.c[name].nullable is True
        assert table.c[name].type.timezone is True


def test_knowledge_edges_match_documented_fields() -> None:
    table = KnowledgeEdge.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "source_key",
        "target_key",
        "edge_type",
        "weight",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(KnowledgeEdge)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert table.c.source_key.type.length == 80
    assert table.c.target_key.type.length == 80
    assert table.c.edge_type.type.length == 30
    assert table.c.weight.server_default.arg.text == "0.5"
    assert isinstance(table.c.weight.type, Float)


def test_memory_issues_keep_stable_keys_and_json_evidence() -> None:
    table = MemoryIssue.__table__
    assert set(table.c.keys()) == {
        "id",
        "issue_key",
        "user_id",
        "issue_type",
        "topic_key",
        "title",
        "evidence_ids",
        "severity",
        "status",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(MemoryIssue)
    assert table.c.issue_key.type.length == 128
    assert table.c.issue_key.unique is True
    assert table.c.issue_key.nullable is False
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert table.c.issue_type.type.length == 30
    assert table.c.topic_key.type.length == 80
    assert table.c.title.type.length == 160
    assert isinstance(table.c.evidence_ids.type, JSONB)
    assert table.c.evidence_ids.nullable is False
    assert table.c.severity.type.length == 16
    assert table.c.status.type.length == 20


def test_memory_models_share_one_migration_metadata() -> None:
    models = (
        User,
        AsyncJob,
        Resume,
        ResumeRevision,
        ResumeAiSuggestion,
        JobDescription,
        Application,
        InterviewSchedule,
        MemorySource,
        MemoryObservation,
        KnowledgeState,
        KnowledgeEdge,
        MemoryIssue,
    )
    expected_tables = {
        "users",
        "async_jobs",
        "resumes",
        "resume_revisions",
        "resume_ai_suggestions",
        "job_descriptions",
        "applications",
        "interview_schedules",
        "memory_sources",
        "memory_observations",
        "knowledge_states",
        "knowledge_edges",
        "memory_issues",
    }
    assert {model.__tablename__ for model in models} == expected_tables
    assert all(model.metadata is Base.metadata for model in models)
