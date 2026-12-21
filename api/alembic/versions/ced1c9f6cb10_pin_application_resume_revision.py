"""Pin an application to a saved resume revision when known."""

import sqlalchemy as sa

from alembic import op

revision = "ced1c9f6cb10"
down_revision = "b7b13dec6ad0"
branch_labels = None
depends_on = None

_FK = "fk_applications_resume_revision_id_resume_revisions"
_INDEX = "ix_applications_resume_revision_id"


def upgrade() -> None:
    # Existing rows have no record of when their resume was picked. Neither
    # application creation time nor the current draft proves which version was sent.
    op.add_column("applications", sa.Column("resume_revision_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        _FK, "applications", "resume_revisions", ["resume_revision_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index(_INDEX, "applications", ["resume_revision_id"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="applications")
    op.drop_constraint(_FK, "applications", type_="foreignkey")
    op.drop_column("applications", "resume_revision_id")
