"""Password hashing and signed authentication-token helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings, get_settings

ACCESS_TOKEN_LIFETIME = timedelta(hours=2)
REFRESH_TOKEN_LIFETIME = timedelta(days=14)
TokenType = Literal["access", "refresh"]

_password_hasher = PasswordHasher()


class InvalidTokenError(ValueError):
    """Raised when a token is malformed, expired, or used for the wrong purpose."""


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password, returning False for malformed or non-matching hashes."""
    try:
        return _password_hasher.verify(password_hash, password)
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        return False


def create_token(
    subject: str,
    *,
    token_type: TokenType,
    session_version: int = 0,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> str:
    """Create an HS256 access or refresh token for a user session."""
    config = settings or get_settings()
    issued_at = now or datetime.now(UTC)
    if issued_at.tzinfo is None:
        issued_at = issued_at.replace(tzinfo=UTC)
    lifetime = ACCESS_TOKEN_LIFETIME if token_type == "access" else REFRESH_TOKEN_LIFETIME
    claims = {
        "sub": subject,
        "typ": token_type,
        "ver": session_version,
        "iat": issued_at.timestamp(),
        "exp": (issued_at + lifetime).timestamp(),
        "jti": str(uuid4()),
    }
    return jwt.encode(claims, config.secret_key.get_secret_value(), algorithm="HS256")


def decode_token(
    token: str,
    *,
    expected_type: TokenType,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> dict[str, object]:
    """Verify signature, expiry, and token purpose before returning its claims."""
    config = settings or get_settings()
    try:
        claims = jwt.decode(
            token,
            config.secret_key.get_secret_value(),
            algorithms=["HS256"],
            options={
                "require": ["sub", "typ", "ver", "iat", "exp", "jti"],
                "verify_exp": now is None,
            },
            leeway=0,
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Token is invalid or expired") from exc

    if claims.get("typ") != expected_type:
        raise InvalidTokenError("Token type is invalid")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise InvalidTokenError("Token subject is invalid")
    if not isinstance(claims.get("ver"), int) or claims["ver"] < 0:
        raise InvalidTokenError("Token session version is invalid")
    if not isinstance(claims.get("jti"), str) or not claims["jti"]:
        raise InvalidTokenError("Token identifier is invalid")

    if now is not None:
        # PyJWT validates against the system clock. Recheck explicitly when a
        # caller supplies a clock, which keeps expiry checks deterministic.
        timestamp = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
        expiration = datetime.fromtimestamp(float(claims["exp"]), UTC)
        if expiration <= timestamp:
            raise InvalidTokenError("Token is invalid or expired")

    return claims
