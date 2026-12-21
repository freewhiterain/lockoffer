import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import Application, JobDescription, Resume, ResumeRevision, User

API_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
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
    "question_bank",
    "question_candidates",
    "question_reviews",
    "sprint_packs",
    "library_documents",
    "library_chunks",
    "chat_threads",
    "chat_messages",
}


def _run_alembic(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["APP_ENV"] = "test"
    environment["DATABASE_URL"] = database_url
    environment["DATABASE_URL_TEST"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=API_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.asyncio
async def test_initial_migration_round_trip_creates_schema_and_vector_index() -> None:
    database_url = os.getenv("DATABASE_URL_TEST")
    assert database_url, (
        "DATABASE_URL_TEST must point to a disposable PostgreSQL 16 + pgvector database"
    )
    database_name = make_url(database_url).database or ""
    assert database_name.endswith("_test"), (
        "migration round-trip requires a database ending in _test"
    )

    upgrade = _run_alembic(database_url, "upgrade", "head")
    assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr

    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            tables = await connection.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                )
            )
            assert set(tables.scalars()) == EXPECTED_TABLES
            review_fields = set(
                await connection.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='public' AND table_name='question_reviews'"
                    )
                )
            )
            assert review_fields == {
                "id",
                "fingerprint",
                "decision",
                "reason",
                "reviewed_at",
                "signals",
                "role_key",
                "bank_question_id",
                "practice_text",
                "published_fingerprint",
            }

            extension = await connection.execute(
                text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
            )
            assert extension.scalar_one() == 1

            vector_type = await connection.execute(
                text(
                    "SELECT udt_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'library_chunks' "
                    "AND column_name = 'embedding'"
                )
            )
            assert vector_type.scalar_one() == "vector"

            hnsw_index = await connection.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'idx_chunks_embedding'")
            )
            index_definition = hnsw_index.scalar_one().lower()
            assert "using hnsw" in index_definition
            assert "vector_cosine_ops" in index_definition

            qb_index = await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE indexname = 'idx_question_bank_embedding'"
                )
            )
            qb_index_def = qb_index.scalar_one().lower()
            assert "using hnsw" in qb_index_def
            assert "vector_cosine_ops" in qb_index_def

            candidate_indexes = await connection.scalars(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = 'question_candidates'"
                )
            )
            indexes = [definition.lower() for definition in candidate_indexes]
            assert any(
                "unique index" in ddl and "(user_id, role_key, fingerprint)" in ddl
                for ddl in indexes
            )
            assert any("(user_id, role_key, fetched_at)" in ddl for ddl in indexes)
            assert any(
                "unique index" in ddl
                and "(fingerprint, user_id)" in ddl
                and "shared_at is not null" in ddl
                for ddl in indexes
            )

            indexes_by_name = dict(
                (
                    await connection.execute(
                        text(
                            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"
                        )
                    )
                ).all()
            )
            assert "(user_id, created_at DESC, id)" in indexes_by_name["ix_job_descriptions_page"]
            recovery = indexes_by_name["ix_async_jobs_recovery"]
            assert "(id) WHERE" in recovery and "'pending'" in recovery and "'running'" in recovery

            history_index = await connection.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = 'chat_messages' AND indexname = 'ix_chat_messages_history'"
                )
            )
            assert "(thread_id, created_at, id)" in history_index
            null_on_delete = set(
                await connection.scalars(
                    text(
                        "SELECT constraint_name FROM information_schema.referential_constraints "
                        "WHERE constraint_schema='public' AND delete_rule='SET NULL'"
                    )
                )
            )
            assert {
                "fk_resumes_target_job_id_job_descriptions",
                "fk_resume_ai_suggestions_job_id_job_descriptions",
            } <= null_on_delete

            direct_replies = await connection.execute(
                text(
                    "SELECT table_name, column_name, udt_name, is_nullable "
                    "FROM information_schema.columns WHERE table_schema = 'public' "
                    "AND (table_name, column_name) IN "
                    "(('chat_messages', 'reply_kind'), ('question_candidates', 'last_drawn_at'),"
                    " ('interview_turns', 'evaluation_id'),"
                    " ('interview_turns', 'evaluation_expires_at'))"
                )
            )
            assert set(direct_replies) == {
                ("chat_messages", "reply_kind", "varchar", "YES"),
                ("question_candidates", "last_drawn_at", "timestamptz", "YES"),
                ("interview_turns", "evaluation_id", "uuid", "YES"),
                ("interview_turns", "evaluation_expires_at", "timestamptz", "YES"),
            }
    finally:
        await engine.dispose()

    downgrade = _run_alembic(database_url, "downgrade", "base")
    assert downgrade.returncode == 0, downgrade.stdout + downgrade.stderr
    reupgrade = _run_alembic(database_url, "upgrade", "head")
    assert reupgrade.returncode == 0, reupgrade.stdout + reupgrade.stderr


@pytest.mark.asyncio
async def test_resume_revision_migration_preserves_unconfirmed_applications(test_engine) -> None:
    """Exercise existing data in the same isolated schema as the other API tests."""
    migration = ScriptDirectory(str(API_ROOT / "alembic")).get_revision("ced1c9f6cb10").module

    def migrate(connection, operation):
        with Operations.context(MigrationContext.configure(connection)):
            operation()

    user_id, job_id, resume_id, revision_id = (uuid4() for _ in range(4))
    async with test_engine.begin() as db:
        await db.run_sync(migrate, migration.downgrade)
        await db.execute(
            insert(User).values(id=user_id, email="seed@example.org", name="A", password_hash="x")
        )
        await db.execute(
            insert(JobDescription).values(
                id=job_id,
                user_id=user_id,
                title="Dev",
                company="A",
                role_category="backend",
                raw_text="Dev",
                parsed_requirements=[],
            )
        )
        await db.execute(
            insert(Resume).values(
                id=resume_id, user_id=user_id, title="Draft", content_json={}, style_config={}
            )
        )
        await db.execute(
            insert(ResumeRevision).values(
                id=revision_id, resume_id=resume_id, version=1, content_json={}
            )
        )
        await db.execute(
            insert(Application).values(
                user_id=user_id, job_id=job_id, resume_id=resume_id, stage="applied"
            )
        )

        await db.run_sync(migrate, migration.upgrade)
        link = select(Application.resume_id, Application.resume_revision_id)
        assert (await db.execute(link)).one() == (resume_id, None)
        await db.execute(update(Application).values(resume_revision_id=revision_id))
        assert (await db.execute(link)).one() == (resume_id, revision_id)
        await db.run_sync(migrate, migration.downgrade)
        assert await db.scalar(select(Application.resume_id)) == resume_id
        assert await db.scalar(select(ResumeRevision.id)) == revision_id

        await db.run_sync(migrate, migration.upgrade)
        assert (await db.execute(link)).one() == (resume_id, None)
        await db.execute(update(Application).values(resume_revision_id=revision_id))
        await db.execute(delete(Resume).where(Resume.id == resume_id))
        assert (await db.execute(link)).one() == (None, None)
