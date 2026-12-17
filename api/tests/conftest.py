from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.security import create_token
from app.main import app
from app.models import Base, User


@pytest_asyncio.fixture
async def test_engine():
    settings = get_settings()
    if not settings.database_url_test:
        pytest.fail("DATABASE_URL_TEST must point to a dedicated PostgreSQL test database")
    schema = f"auth_test_{uuid4().hex}"
    admin_engine = create_async_engine(settings.database_url_test, pool_pre_ping=True)
    engine = None
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_async_engine(
            settings.database_url_test,
            pool_pre_ping=True,
            connect_args={
                "server_settings": {"search_path": f"{schema},public"},
            },
        )
        async with engine.begin() as connection:
            await connection.execute(
                text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
            )
            # Each schema is new. With checkfirst=True, PostgreSQL can resolve
            # the same names in public after the migration or seed tests, so
            # committed multi-connection tests would share each other's data.
            await connection.run_sync(Base.metadata.create_all, checkfirst=False)
        yield engine
    finally:
        if engine is not None:
            await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin_engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine) -> AsyncIterator[AsyncSession]:
    async with test_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest_asyncio.fixture
async def client(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncClient]:
    async def defer_memory_job(job_id) -> None:
        del job_id

    monkeypatch.setattr("app.services.memory_recalculation.execute_async_job", defer_memory_job)

    async def override_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db_session, None)


@pytest_asyncio.fixture
async def api_user(client: AsyncClient, db_session: AsyncSession) -> User:
    """A signed-in client and its owner in this test's isolated transaction."""
    user = User(name="练习者", email="practice@example.org", password_hash="unused")
    db_session.add(user)
    await db_session.commit()
    token = create_token(str(user.id), token_type="access")
    client.headers["Authorization"] = f"Bearer {token}"
    return user
