import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import MetaData, Table, delete, func, insert, inspect, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import (
    Application,
    JobDescription,
    Offer,
    QuestionBankItem,
    Resume,
    ResumeRevision,
    User,
)

API_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "users",
    "offers",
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


def _run_alembic(database_url: str, *args: str) -> None:
    environment = os.environ.copy()
    environment["APP_ENV"] = "test"
    environment["DATABASE_URL"] = database_url
    environment["DATABASE_URL_TEST"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=API_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def migrate(connection, operation):
    with Operations.context(MigrationContext.configure(connection)):
        operation()


def _fingerprint_indexes(connection):
    return {
        index["name"]: index.get("duplicates_constraint")
        for index in inspect(connection).get_indexes("question_bank")
        if index["unique"] and index["column_names"] == ["fingerprint"]
    }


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

    _run_alembic(database_url, "upgrade", "head")
    _run_alembic(database_url, "check")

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
            assert await connection.run_sync(_fingerprint_indexes) == {
                "ix_question_bank_fingerprint": None
            }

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
            assert "(user_id)" in indexes_by_name["ix_offers_user_id"]
            assert "(application_id)" in indexes_by_name["ix_offers_application_id"]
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

    _run_alembic(database_url, "downgrade", "base")
    _run_alembic(database_url, "upgrade", "head")
    _run_alembic(database_url, "check")


@pytest.mark.asyncio
async def test_question_bank_migration_preserves_rows_and_fingerprint_upserts(test_engine) -> None:
    migration = ScriptDirectory(str(API_ROOT / "alembic")).get_revision("e1726be293a6").module
    question = pg_insert(QuestionBankItem).values(
        fingerprint="a" * 64,
        topic_key="sql",
        topic_label="SQL",
        role_category="backend",
        domain_group="database",
        difficulty_level=1,
        question_text="What is an index?",
        embedding=[1.0] * 1024,
        tsv=func.to_tsvector("index"),
    )
    query = select(QuestionBankItem.id, QuestionBankItem.question_text)
    async with test_engine.begin() as db:
        original_id = await db.scalar(question.returning(QuestionBankItem.id))
        await db.run_sync(migrate, migration.downgrade)
        assert await db.run_sync(_fingerprint_indexes) == {
            "ix_question_bank_fingerprint": None,
            "uq_question_bank_fingerprint": "uq_question_bank_fingerprint",
        }
        assert (await db.execute(query)).one() == (original_id, "What is an index?")

        await db.run_sync(migrate, migration.upgrade)
        assert await db.run_sync(_fingerprint_indexes) == {"ix_question_bank_fingerprint": None}
        assert (await db.execute(query)).one() == (original_id, "What is an index?")
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.execute(question)
        await db.execute(
            question.on_conflict_do_update(
                index_elements=[QuestionBankItem.fingerprint],
                set_={"question_text": "How does an index work?"},
            )
        )
        assert (await db.execute(query)).one() == (original_id, "How does an index work?")


@pytest.mark.asyncio
async def test_resume_revision_migration_preserves_unconfirmed_applications(test_engine) -> None:
    """Exercise existing data in the same isolated schema as the other API tests."""
    migration = ScriptDirectory(str(API_ROOT / "alembic")).get_revision("ced1c9f6cb10").module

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


async def _seed_legacy_offers(db, accounts):
    migration = ScriptDirectory(str(API_ROOT / "alembic")).get_revision("71b4ca65d83e").module
    await db.run_sync(migrate, migration.downgrade)
    # Reflect the old schema so the ORM cannot add its new offer_weights default.
    users = await db.run_sync(lambda conn: Table("users", MetaData(), autoload_with=conn))
    await db.execute(
        insert(users),
        [
            {
                "id": uid,
                "name": "A",
                "email": f"{uid}@example.org",
                "password_hash": "x",
                "preferences": prefs,
            }
            for uid, prefs in accounts.items()
        ],
    )
    return migration


async def _seed_applications(db, owner, *application_ids):
    job_id = uuid4()
    await db.execute(
        insert(JobDescription).values(
            id=job_id,
            user_id=owner,
            title="Dev",
            company="青杉",
            role_category="backend",
            raw_text="Dev",
            parsed_requirements=[],
        )
    )
    await db.execute(
        insert(Application),
        [
            {"id": aid, "user_id": owner, "job_id": job_id, "stage": "offer"}
            for aid in application_ids
        ],
    )


@pytest.mark.asyncio
async def test_offer_migration_round_trips_accounts_and_existing_applications(test_engine):
    alice, bob, empty, weights_only = (uuid4() for _ in range(4))
    app_id, duplicate_id = uuid4(), uuid4()
    first, second, third = (uuid4() for _ in range(3))
    created = datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=UTC)
    details = {"company": "青杉", "role": "Dev", "base_monthly_k": 25.5, "notes": "私密"}
    item = {**details, "id": str(first), "created_at": created.isoformat()}
    linked = {
        **item,
        "id": str(second),
        "application_id": str(app_id),
        "created_at": "2026-01-03T00:00:00+00:00",
    }
    other = {**item, "id": str(third), "notes": "Bob"}
    prefs = {"theme": "dark", "__lockoffer_auth": {"session_version": 2}}
    key = "__lockoffer_offers"
    accounts = {
        alice: {**prefs, key: {"items": [item, linked], "weights": {"team": 60}}},
        bob: {key: {"items": [other], "weights": {"growth": 90}, "custom": [1]}},
        empty: {"theme": "light"},
        weights_only: {key: {"items": [], "weights": {"wlb": 75}}},
    }
    async with test_engine.begin() as db:
        await db.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        migration = await _seed_legacy_offers(db, accounts)
        await _seed_applications(db, alice, app_id, duplicate_id)

        await db.run_sync(migrate, migration.upgrade)
        snapshots = await db.execute(select(User.id, User.preferences, User.offer_weights))
        assert {uid: (p, w) for uid, p, w in snapshots} == {
            alice: (prefs, {"team": 60}),
            bob: ({key: {"custom": [1]}}, {"growth": 90}),
            empty: (accounts[empty], {}),
            weights_only: ({}, {"wlb": 75}),
        }
        query = select(
            Offer.id, Offer.user_id, Offer.application_id, Offer.details, Offer.created_at
        )
        rows = {row.id: row for row in await db.execute(query)}
        assert set(rows) == {first, second, third}
        assert rows[first] == (first, alice, None, details, created)
        assert rows[second] == (second, alice, app_id, details, datetime(2026, 1, 3, tzinfo=UTC))
        assert rows[third] == (third, bob, None, {**details, "notes": "Bob"}, created)
        assert set(await db.scalars(select(Application.id))) == {app_id, duplicate_id}

        await db.run_sync(migrate, migration.downgrade)
        assert dict((await db.execute(select(User.id, User.preferences))).all()) == accounts
        await db.run_sync(migrate, migration.upgrade)
        assert {row.id: row for row in await db.execute(query)} == rows
        await db.execute(delete(Application).where(Application.id == app_id))
        assert (await db.execute(query.where(Offer.id == second))).one().application_id is None
        await db.execute(delete(User).where(User.id == bob))
        assert set(await db.scalars(select(Offer.id))) == {first, second}


@pytest.mark.asyncio
async def test_offer_migration_repairs_duplicate_ids_and_invalid_metadata(test_engine):
    owner, other = sorted([uuid4(), uuid4()])
    offer_id, app_id = uuid4(), uuid4()
    item = {
        "id": str(offer_id),
        "company": "A",
        "role": "Dev",
        "base_monthly_k": 20,
        "created_at": "2026-01-02T08:00:00+08:00",
    }
    duplicate = {**item, "company": "B", "created_at": "not a date"}
    copied = {**item, "company": "C", "application_id": str(app_id)}
    broken = {
        **item,
        "company": "D",
        "id": "bad",
        "application_id": "bad",
        "created_at": "infinity",
    }
    key = "__lockoffer_offers"
    async with test_engine.begin() as db:
        migration = await _seed_legacy_offers(
            db,
            {
                owner: {key: {"items": [item, duplicate]}},
                other: {key: {"items": [copied, broken]}},
            },
        )
        await _seed_applications(db, owner, app_id)
        await db.run_sync(migrate, migration.upgrade)
        query = select(
            Offer.id, Offer.user_id, Offer.application_id, Offer.details, Offer.created_at
        )
        rows = (await db.execute(query.order_by(Offer.details["company"].astext))).all()
        assert [row.details["company"] for row in rows] == ["A", "B", "C", "D"]
        assert [row.user_id for row in rows] == [owner, owner, other, other]
        assert len({row.id for row in rows}) == 4 and rows[0].id == offer_id
        assert all(row.application_id is None for row in rows)
        assert rows[0].created_at == rows[2].created_at == datetime(2026, 1, 2, tzinfo=UTC)
        now = await db.scalar(select(func.now()))
        assert rows[1].created_at == rows[3].created_at == now


@pytest.mark.asyncio
async def test_offer_migration_keeps_only_unparsed_data_in_private_preferences(test_engine):
    mixed, malformed, invalid_weights, non_object = (uuid4() for _ in range(4))
    key = "__lockoffer_offers"
    details = {"company": "A", "role": "Dev", "base_monthly_k": 25}
    item = {**details, "created_at": "10000-01-01T00:00:00+00:00"}
    accounts = {
        mixed: {key: {"items": [item, "orphan", None], "weights": {"team": 50}}, "theme": "dark"},
        malformed: {key: "unknown"},
        invalid_weights: {key: {"weights": [100]}},
        non_object: [key],
    }
    async with test_engine.begin() as db:
        migration = await _seed_legacy_offers(db, accounts)
        await db.run_sync(migrate, migration.upgrade)
        offer = (await db.execute(select(Offer.__table__))).one()
        assert offer.user_id == mixed and offer.details == details
        assert offer.created_at == await db.scalar(select(func.now()))
        snapshots = await db.execute(select(User.id, User.preferences, User.offer_weights))
        assert {uid: (p, w) for uid, p, w in snapshots} == {
            mixed: ({key: {"unparsed": {"items": ["orphan"]}}, "theme": "dark"}, {"team": 50}),
            malformed: ({key: {"unparsed": "unknown"}}, {}),
            invalid_weights: ({key: {"unparsed": {"weights": [100]}}}, {}),
            non_object: ([key], {}),
        }
        await db.run_sync(migrate, migration.downgrade)
        await db.run_sync(migrate, migration.upgrade)
        assert (await db.execute(select(Offer.__table__))).one() == offer
