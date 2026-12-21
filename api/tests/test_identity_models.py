from uuid import UUID

from sqlalchemy import Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.database import engine, get_db_session
from app.models.base import Base
from app.models.jobs import AsyncJob
from app.models.users import User


def _assert_uuid_v4_primary_key(model) -> None:
    column = model.__table__.c.id
    assert column.primary_key is True
    assert isinstance(column.type, Uuid)
    assert column.type.as_uuid is True
    assert column.default is not None
    assert column.default.arg.__name__ == "uuid4"
    generated_id = column.default.arg(None)
    assert isinstance(generated_id, UUID)
    assert generated_id.version == 4


def _assert_timestamp_columns(model) -> None:
    for name in ("created_at", "updated_at"):
        column = model.__table__.c[name]
        assert column.nullable is False
        assert column.type.timezone is True
        assert column.server_default is not None


def test_user_model_matches_documented_schema() -> None:
    assert User.__tablename__ == "users"
    assert set(User.__table__.c.keys()) == {
        "id",
        "email",
        "password_hash",
        "name",
        "avatar_url",
        "target_role",
        "target_level",
        "preferences",
        "offer_weights",
        "created_at",
        "updated_at",
    }
    _assert_uuid_v4_primary_key(User)
    _assert_timestamp_columns(User)

    assert User.__table__.c.email.type.length == 255
    assert User.__table__.c.email.nullable is False
    assert User.__table__.c.email.unique is True
    assert User.__table__.c.password_hash.type.length == 255
    assert User.__table__.c.name.type.length == 80
    assert isinstance(User.__table__.c.avatar_url.type, Text)
    assert User.__table__.c.target_role.type.length == 80
    assert User.__table__.c.target_level.type.length == 32
    assert User.__table__.c.target_level.server_default.arg.text == "'junior'"
    assert isinstance(User.__table__.c.preferences.type, JSONB)
    assert User.__table__.c.preferences.nullable is False
    weights = User.__table__.c.offer_weights
    assert isinstance(weights.type, JSONB)
    assert weights.nullable is False
    assert weights.server_default.arg.text == "'{}'::jsonb"


def test_async_job_model_matches_documented_schema() -> None:
    assert AsyncJob.__tablename__ == "async_jobs"
    assert set(AsyncJob.__table__.c.keys()) == {
        "id",
        "user_id",
        "job_type",
        "status",
        "progress",
        "payload",
        "result",
        "error_message",
        "created_at",
        "updated_at",
    }
    _assert_uuid_v4_primary_key(AsyncJob)
    _assert_timestamp_columns(AsyncJob)

    user_id = AsyncJob.__table__.c.user_id
    assert user_id.index is True
    assert {foreign_key.target_fullname for foreign_key in user_id.foreign_keys} == {"users.id"}
    assert AsyncJob.__table__.c.job_type.type.length == 40
    assert AsyncJob.__table__.c.status.type.length == 20
    assert AsyncJob.__table__.c.progress.server_default.arg.text == "0"
    assert isinstance(AsyncJob.__table__.c.payload.type, JSONB)
    assert AsyncJob.__table__.c.payload.nullable is False
    assert isinstance(AsyncJob.__table__.c.result.type, JSONB)
    assert isinstance(AsyncJob.__table__.c.error_message.type, Text)


def test_async_database_session_uses_shared_model_metadata() -> None:
    assert isinstance(engine, AsyncEngine)
    assert engine.url.drivername == "postgresql+asyncpg"
    assert callable(get_db_session)
    assert Base.metadata is User.metadata is AsyncJob.metadata
