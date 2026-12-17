"""Keep history when its optional context is removed."""

from alembic import op

revision = "b6933cbab089"
down_revision = "986f63ecc057"
branch_labels = None
depends_on = None

_LINKS = (
    ("interview_sessions", "application_id", "applications"),
    ("interview_sessions", "job_id", "job_descriptions"),
    ("interview_sessions", "resume_id", "resumes"),
    ("chat_threads", "context_application_id", "applications"),
)


def _replace_links(ondelete: str | None) -> None:
    for table, column, parent in _LINKS:
        name = op.f(f"fk_{table}_{column}_{parent}")
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, parent, [column], ["id"], ondelete=ondelete)


def upgrade() -> None:
    _replace_links("SET NULL")


def downgrade() -> None:
    _replace_links(None)
