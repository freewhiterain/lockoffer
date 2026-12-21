import math
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import (
    Application,
    InterviewSchedule,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeState,
    LibraryChunk,
    LibraryDocument,
    Resume,
    ResumeRevision,
    User,
)
from app.providers.embedding import MockEmbeddingProvider
from app.providers.storage import LocalStorageProvider
from app.seeds.demo_seed import DEMO_EMAIL, DEMO_PASSWORD, seed_demo
from app.services.interview_engine.mistakes import list_mistakes

API_ROOT = Path(__file__).resolve().parents[1]


def _migrate_test_database(database_url: str) -> None:
    environment = os.environ.copy()
    environment["APP_ENV"] = "test"
    environment["DATABASE_URL"] = database_url
    environment["DATABASE_URL_TEST"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.asyncio
async def test_demo_seed_is_complete_and_idempotent(tmp_path: Path) -> None:
    database_url = os.getenv("DATABASE_URL_TEST")
    assert database_url, "DATABASE_URL_TEST must point to a disposable PostgreSQL test database"
    assert (make_url(database_url).database or "").endswith("_test")
    _migrate_test_database(database_url)

    engine = create_async_engine(database_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    storage = LocalStorageProvider(tmp_path / "seed-uploads")
    embeddings = MockEmbeddingProvider(dimensions=1024)
    now = datetime.now(UTC).replace(microsecond=0)

    try:
        await seed_demo(
            session_factory,
            storage_provider=storage,
            embedding_provider=embeddings,
            now=now,
        )
        await seed_demo(
            session_factory,
            storage_provider=storage,
            embedding_provider=embeddings,
            now=now,
        )

        async with session_factory() as session:
            user = await session.scalar(select(User).where(User.email == DEMO_EMAIL))
            assert user is not None
            assert PasswordHasher().verify(user.password_hash, DEMO_PASSWORD)

            async def count(model: type, *conditions: object) -> int:
                statement = select(func.count()).select_from(model)
                for condition in conditions:
                    statement = statement.where(condition)
                return int(await session.scalar(statement) or 0)

            assert await count(Resume, Resume.user_id == user.id) == 2
            notebook = await list_mistakes(
                session, user_id=user.id, status=None, topic_key=None, page=1, page_size=20
            )
            assert notebook["total"] == 0
            assert await count(JobDescription, JobDescription.user_id == user.id) == 3
            assert await count(Application, Application.user_id == user.id) == 3
            bindings = (
                await session.execute(
                    select(Resume, ResumeRevision)
                    .select_from(Application)
                    .join(Resume, Resume.id == Application.resume_id)
                    .join(ResumeRevision, ResumeRevision.id == Application.resume_revision_id)
                    .where(Application.user_id == user.id)
                )
            ).all()
            assert len(bindings) == 3
            for resume, revision in bindings:
                assert revision.resume_id == resume.id
                assert revision.version == resume.version
                assert revision.content_json["title"] == resume.title
                assert revision.content_json["content_json"] == resume.content_json
            assert (
                await count(
                    InterviewSession,
                    InterviewSession.user_id == user.id,
                    InterviewSession.status == "completed",
                )
                == 2
            )
            assert (
                await count(
                    InterviewTurn,
                    InterviewTurn.session_id.in_(
                        select(InterviewSession.id).where(InterviewSession.user_id == user.id)
                    ),
                )
                == 3
            )
            assert (
                await count(
                    InterviewTurn,
                    InterviewTurn.retry_question_text.is_not(None),
                    InterviewTurn.session_id.in_(
                        select(InterviewSession.id).where(InterviewSession.user_id == user.id)
                    ),
                )
                == 1
            )

            for practice_id in await session.scalars(
                select(InterviewSession.id).where(InterviewSession.user_id == user.id)
            ):
                indices = await session.scalars(
                    select(InterviewTurn.turn_index)
                    .where(InterviewTurn.session_id == practice_id)
                    .order_by(InterviewTurn.turn_index)
                )
                numbers = list(indices)
                assert numbers and numbers == list(range(1, len(numbers) + 1))

            schedule = await session.scalar(
                select(InterviewSchedule).where(InterviewSchedule.user_id == user.id)
            )
            assert schedule is not None
            assert schedule.start_at - now == timedelta(hours=36)
            assert schedule.status == "upcoming"

            states = list(
                (
                    await session.scalars(
                        select(KnowledgeState).where(KnowledgeState.user_id == user.id)
                    )
                ).all()
            )
            assert len(states) == 12
            assert {state.status for state in states} == {
                "mastered",
                "proficient",
                "at_risk",
                "gap",
                "unassessed",
            }

            documents = list(
                (
                    await session.scalars(
                        select(LibraryDocument).where(LibraryDocument.user_id == user.id)
                    )
                ).all()
            )
            chunks = list(
                (
                    await session.scalars(
                        select(LibraryChunk).where(LibraryChunk.user_id == user.id)
                    )
                ).all()
            )
            assert len(documents) == 2
            assert len(chunks) == 4
            assert all(document.chunk_count == 2 for document in documents)
            assert all(document.parse_status == "completed" for document in documents)
            assert all(len(chunk.embedding) == 1024 for chunk in chunks)
            assert all(
                math.isclose(
                    math.sqrt(sum(value * value for value in chunk.embedding)),
                    1.0,
                    abs_tol=1e-6,
                )
                for chunk in chunks
            )
            for document in documents:
                assert await storage.get(document.file_url)
    finally:
        await engine.dispose()
