from uuid import UUID

from sqlalchemy import Boolean, DateTime, Integer, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base
from app.models.career import Application, InterviewSchedule, JobDescription
from app.models.jobs import AsyncJob
from app.models.resumes import Resume, ResumeAiSuggestion, ResumeRevision
from app.models.users import User


def _assert_common_columns(model) -> None:
    table = model.__table__
    assert table.c.id.primary_key is True
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.default.is_callable is True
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


def test_resume_tables_match_documented_fields_and_constraints() -> None:
    expected_columns = {
        Resume: {
            "id",
            "user_id",
            "title",
            "template_id",
            "target_job_id",
            "content_json",
            "style_config",
            "version",
            "is_primary",
            "created_at",
            "updated_at",
        },
        ResumeRevision: {
            "id",
            "resume_id",
            "version",
            "content_json",
            "change_summary",
            "created_at",
            "updated_at",
        },
        ResumeAiSuggestion: {
            "id",
            "resume_id",
            "job_id",
            "section_path",
            "suggestion_type",
            "original_text",
            "suggested_text",
            "reason",
            "evidence_source",
            "status",
            "created_at",
            "updated_at",
        },
    }
    for model, columns in expected_columns.items():
        assert set(model.__table__.c.keys()) == columns
        _assert_common_columns(model)

    assert Resume.__tablename__ == "resumes"
    assert Resume.__table__.c.user_id.index is True
    _assert_foreign_key(Resume.__table__.c.user_id, "users.id")
    assert Resume.__table__.c.target_job_id.nullable is True
    _assert_foreign_key(Resume.__table__.c.target_job_id, "job_descriptions.id", "SET NULL")
    assert Resume.__table__.c.title.type.length == 120
    assert Resume.__table__.c.template_id.type.length == 50
    assert Resume.__table__.c.template_id.server_default.arg.text == "'atelier-clean'"
    assert Resume.__table__.c.version.server_default.arg.text == "1"
    assert isinstance(Resume.__table__.c.content_json.type, JSONB)
    assert isinstance(Resume.__table__.c.style_config.type, JSONB)
    assert isinstance(Resume.__table__.c.is_primary.type, Boolean)
    assert Resume.__table__.c.is_primary.server_default.arg.text == "false"

    assert ResumeRevision.__tablename__ == "resume_revisions"
    _assert_foreign_key(ResumeRevision.__table__.c.resume_id, "resumes.id", "CASCADE")
    assert ResumeRevision.__table__.c.change_summary.type.length == 255
    assert isinstance(ResumeRevision.__table__.c.content_json.type, JSONB)

    assert ResumeAiSuggestion.__tablename__ == "resume_ai_suggestions"
    _assert_foreign_key(ResumeAiSuggestion.__table__.c.resume_id, "resumes.id", "CASCADE")
    _assert_foreign_key(ResumeAiSuggestion.__table__.c.job_id, "job_descriptions.id", "SET NULL")
    assert ResumeAiSuggestion.__table__.c.job_id.nullable is True
    assert ResumeAiSuggestion.__table__.c.section_path.type.length == 120
    assert ResumeAiSuggestion.__table__.c.suggestion_type.type.length == 30
    assert isinstance(ResumeAiSuggestion.__table__.c.evidence_source.type, JSONB)
    assert ResumeAiSuggestion.__table__.c.status.server_default.arg.text == "'pending'"


def test_job_description_matches_documented_fields() -> None:
    table = JobDescription.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "company",
        "title",
        "role_category",
        "employment_type",
        "city",
        "salary_range",
        "source_url",
        "raw_text",
        "parsed_requirements",
        "input_hash",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(JobDescription)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert table.c.company.type.length == 120
    assert table.c.title.type.length == 120
    assert table.c.role_category.type.length == 50
    assert table.c.employment_type.type.length == 30
    assert table.c.employment_type.server_default.arg.text == "'campus'"
    assert table.c.city.type.length == 60
    assert table.c.salary_range.type.length == 60
    assert isinstance(table.c.source_url.type, Text)
    assert isinstance(table.c.raw_text.type, Text)
    assert table.c.raw_text.nullable is False
    assert isinstance(table.c.parsed_requirements.type, JSONB)
    assert table.c.parsed_requirements.nullable is False
    assert table.c.input_hash.type.length == 64
    assert table.c.input_hash.index is True
    assert table.c.input_hash.nullable is True


def test_applications_match_documented_foreign_keys_and_defaults() -> None:
    table = Application.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "job_id",
        "resume_id",
        "resume_revision_id",
        "stage",
        "position_order",
        "deadline_at",
        "notes",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(Application)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    _assert_foreign_key(table.c.job_id, "job_descriptions.id", "CASCADE")
    assert table.c.resume_id.nullable is True
    _assert_foreign_key(table.c.resume_id, "resumes.id", "SET NULL")
    assert table.c.resume_revision_id.nullable is True
    assert table.c.resume_revision_id.index is True
    _assert_foreign_key(table.c.resume_revision_id, "resume_revisions.id", "SET NULL")
    assert table.c.stage.type.length == 30
    assert isinstance(table.c.position_order.type, Integer)
    assert table.c.position_order.server_default.arg.text == "0"
    assert isinstance(table.c.deadline_at.type, DateTime)
    assert table.c.deadline_at.type.timezone is True
    assert isinstance(table.c.notes.type, Text)


def test_interview_schedules_match_documented_fields_and_indexes() -> None:
    table = InterviewSchedule.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "application_id",
        "title",
        "event_type",
        "start_at",
        "end_at",
        "location_or_link",
        "status",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(InterviewSchedule)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert table.c.application_id.nullable is True
    _assert_foreign_key(table.c.application_id, "applications.id", "CASCADE")
    assert table.c.title.type.length == 160
    assert table.c.event_type.type.length == 30
    assert isinstance(table.c.start_at.type, DateTime)
    assert table.c.start_at.type.timezone is True
    assert table.c.start_at.index is True
    assert isinstance(table.c.end_at.type, DateTime)
    assert table.c.end_at.type.timezone is True
    assert isinstance(table.c.location_or_link.type, Text)
    assert table.c.status.type.length == 20
    assert table.c.status.server_default.arg.text == "'upcoming'"


def test_resume_and_career_models_share_migration_metadata() -> None:
    assert User.metadata is AsyncJob.metadata is Base.metadata
    assert Application.metadata is Base.metadata
    assert set(Base.metadata.tables) >= {
        "users",
        "async_jobs",
        "resumes",
        "resume_revisions",
        "resume_ai_suggestions",
        "job_descriptions",
        "applications",
        "interview_schedules",
    }
