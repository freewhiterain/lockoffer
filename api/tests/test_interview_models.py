from uuid import UUID

from sqlalchemy import DateTime, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base
from app.models.career import Application, InterviewSchedule, JobDescription
from app.models.interviews import InterviewSession, InterviewTurn, SprintPack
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
    assert table.c.updated_at.type.timezone is True
    assert table.c.updated_at.nullable is False
    assert table.c.updated_at.server_default is not None


def _assert_foreign_key(column, target: str, ondelete: str | None = None) -> None:
    assert len(column.foreign_keys) == 1
    foreign_key = next(iter(column.foreign_keys))
    assert foreign_key.target_fullname == target
    assert foreign_key.ondelete == ondelete


def test_interview_sessions_match_documented_optional_links_and_scores() -> None:
    table = InterviewSession.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "session_kind",
        "application_id",
        "job_id",
        "resume_id",
        "interview_type",
        "days_until_interview",
        "blueprint_json",
        "audio_file_url",
        "status",
        "total_score",
        "verdict",
        "report_json",
        "post_checklist",
        "created_at",
        "completed_at",
        "updated_at",
    }
    _assert_common_columns(InterviewSession)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    for name, target in (
        ("application_id", "applications.id"),
        ("job_id", "job_descriptions.id"),
        ("resume_id", "resumes.id"),
    ):
        assert table.c[name].nullable is True
        _assert_foreign_key(table.c[name], target, "SET NULL")
    assert isinstance(table.c.session_kind.type, String)
    assert table.c.session_kind.type.length == 20
    assert table.c.session_kind.nullable is False
    assert table.c.interview_type.type.length == 30
    assert table.c.interview_type.server_default.arg.text == "'tech_1'"
    assert table.c.days_until_interview.nullable is True
    assert isinstance(table.c.blueprint_json.type, JSONB)
    assert table.c.blueprint_json.nullable is True
    assert isinstance(table.c.audio_file_url.type, Text)
    assert table.c.audio_file_url.nullable is True
    assert table.c.status.type.length == 20
    assert table.c.status.nullable is False
    assert isinstance(table.c.total_score.type, Integer)
    assert table.c.total_score.nullable is True
    assert table.c.verdict.type.length == 30
    assert table.c.verdict.nullable is True
    assert isinstance(table.c.report_json.type, JSONB)
    assert isinstance(table.c.post_checklist.type, JSONB)
    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is True
    assert table.c.created_at.server_default is None
    assert isinstance(table.c.completed_at.type, DateTime)
    assert table.c.completed_at.nullable is True
    assert table.c.completed_at.type.timezone is True


def test_interview_turns_cascade_and_preserve_retry_fields() -> None:
    table = InterviewTurn.__table__
    assert set(table.c.keys()) == {
        "id",
        "session_id",
        "turn_index",
        "quota_type",
        "topic_key",
        "difficulty_level",
        "question_text",
        "followups_json",
        "answer_text",
        "audio_duration_sec",
        "evaluation_id",
        "evaluation_expires_at",
        "score",
        "evaluation_json",
        "retry_question_text",
        "retry_answer_text",
        "retry_score",
        "retry_diff_summary",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(InterviewTurn)
    _assert_foreign_key(table.c.session_id, "interview_sessions.id", "CASCADE")
    assert table.c.turn_index.nullable is False
    assert table.c.quota_type.type.length == 20
    assert table.c.topic_key.type.length == 80
    assert table.c.difficulty_level.nullable is False
    assert isinstance(table.c.question_text.type, Text)
    assert table.c.question_text.nullable is False
    assert isinstance(table.c.followups_json.type, JSONB)
    assert table.c.followups_json.server_default.arg.text == "'[]'"
    assert isinstance(table.c.evaluation_id.type, Uuid)
    assert table.c.evaluation_expires_at.type.timezone is True
    for name in (
        "answer_text",
        "audio_duration_sec",
        "evaluation_id",
        "evaluation_expires_at",
        "score",
        "evaluation_json",
        "retry_question_text",
        "retry_answer_text",
        "retry_score",
        "retry_diff_summary",
    ):
        assert table.c[name].nullable is True


def test_sprint_packs_match_documented_payload_and_cascade() -> None:
    table = SprintPack.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "application_id",
        "content_json",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(SprintPack)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    _assert_foreign_key(table.c.application_id, "applications.id", "CASCADE")
    assert isinstance(table.c.content_json.type, JSONB)
    assert table.c.content_json.nullable is False


def test_interview_models_share_one_migration_metadata() -> None:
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
        InterviewSession,
        InterviewTurn,
        SprintPack,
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
        "interview_sessions",
        "interview_turns",
        "sprint_packs",
    }
    assert {model.__tablename__ for model in models} == expected_tables
    assert all(model.metadata is Base.metadata for model in models)
