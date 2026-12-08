from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.core.config import Settings
from app.core.security import (
    ACCESS_TOKEN_LIFETIME,
    REFRESH_TOKEN_LIFETIME,
    InvalidTokenError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_password_hash_is_argon2_and_verifies_without_exposing_plaintext() -> None:
    password = "correct horse battery"

    password_hash = hash_password(password)

    assert password_hash.startswith("$argon2id$")
    assert password not in password_hash
    assert verify_password(password_hash, password)
    assert not verify_password(password_hash, "incorrect password")


def test_access_and_refresh_tokens_have_documented_expirations_and_types() -> None:
    now = datetime.now(UTC)
    subject = str(uuid4())
    settings = Settings(secret_key="test-secret-key-with-at-least-32-characters", _env_file=None)

    access = create_token(
        subject, token_type="access", session_version=3, settings=settings, now=now
    )
    refresh = create_token(
        subject, token_type="refresh", session_version=3, settings=settings, now=now
    )
    access_claims = jwt.decode(
        access,
        settings.secret_key.get_secret_value(),
        algorithms=["HS256"],
        options={"verify_exp": False},
    )
    refresh_claims = jwt.decode(
        refresh,
        settings.secret_key.get_secret_value(),
        algorithms=["HS256"],
        options={"verify_exp": False},
    )

    assert access_claims["typ"] == "access"
    assert refresh_claims["typ"] == "refresh"
    assert access_claims["ver"] == refresh_claims["ver"] == 3
    assert datetime.fromtimestamp(access_claims["exp"], UTC) - now == ACCESS_TOKEN_LIFETIME
    assert datetime.fromtimestamp(refresh_claims["exp"], UTC) - now == REFRESH_TOKEN_LIFETIME
    assert decode_token(access, expected_type="access", settings=settings)["sub"] == subject


def test_token_decoder_rejects_wrong_type_expired_and_invalid_signature() -> None:
    subject = str(uuid4())
    now = datetime.now(UTC)
    settings = Settings(secret_key="test-secret-key-with-at-least-32-characters", _env_file=None)
    access = create_token(subject, token_type="access", settings=settings, now=now)
    refresh = create_token(subject, token_type="refresh", settings=settings, now=now)
    expired = create_token(
        subject,
        token_type="refresh",
        settings=settings,
        now=now - timedelta(days=15),
    )
    forged = jwt.encode(
        {"sub": subject, "typ": "access", "ver": 0, "exp": now + timedelta(hours=1)},
        "wrong-secret-key-with-at-least-32-characters",
        algorithm="HS256",
    )

    with pytest.raises(InvalidTokenError):
        decode_token(access, expected_type="refresh", settings=settings)
    with pytest.raises(InvalidTokenError):
        decode_token(expired, expected_type="refresh", settings=settings)
    with pytest.raises(InvalidTokenError):
        decode_token(forged, expected_type="access", settings=settings)
    assert decode_token(refresh, expected_type="refresh", settings=settings)["sub"] == subject

