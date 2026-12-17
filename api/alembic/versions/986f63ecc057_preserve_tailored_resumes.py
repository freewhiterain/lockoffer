"""Keep history when its optional context is removed."""

from alembic import op

revision = "986f63ecc057"
down_revision = "6341acb5ae23"
branch_labels = None
depends_on = None

_LINKS = (
    ("resumes", "target_job_id", "job_descriptions"),
    ("resume_ai_suggestions", "job_id", "job_descriptions"),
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
