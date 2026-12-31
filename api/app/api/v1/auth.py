from __future__ import annotations

import hashlib
import hmac
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import abuse, trial_api, trial_transport
from app.core.config import Settings, get_settings, model_scope
from app.core.database import get_db_session
from app.core.responses import APIError, success_response
from app.core.security import (
    InvalidTokenError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import User

router = APIRouter()
_DEMO_EMAIL = "demo@lockoffer.ai"
_AUTH_METADATA_KEY = "__lockoffer_auth"
_INTERNAL_PREF_KEYS = {
    "__lockoffer_auth",
    "__lockoffer_offers",
    "_auth_metadata",
    "_llm_config",
    "_speech_config",
}
_bearer = HTTPBearer(auto_error=False)


class RegisterBody(BaseModel):
    email: EmailStr
    password: str
    name: str = Field(min_length=1, max_length=80)
    target_role: str | None = Field(default=None, max_length=80)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("password")
    @classmethod
    def require_minimum_password_length(cls, value: str) -> str:
        if len(value) < 8:
            raise ValueError("密码至少需要 8 位")
        return value

    @field_validator("name")
    @classmethod
    def require_non_blank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("姓名不能为空")
        return value.strip()


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class RefreshBody(BaseModel):
    refresh_token: str = Field(min_length=1)


class ProfilePatchBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    target_role: str | None = Field(default=None, max_length=80)
    target_level: str | None = Field(default=None, max_length=32)
    preferences: dict[str, Any] | None = None

    @field_validator("target_level")
    @classmethod
    def normalize_target_level(cls, value: str | None) -> str:
        # Older forms sent null for "暂不指定". Omitted fields remain untouched.
        return (value or "").strip() or "auto"


def _auth_metadata(user: User) -> tuple[int, dict[str, dict[str, Any]]]:
    # Password login, refresh, HTTP requests and the voice WebSocket all pass here.
    if user.email.lower() == _DEMO_EMAIL and not get_settings().demo_mode:
        raise APIError(401, 40101, "登录状态已失效，请重新登录")
    preferences = user.preferences if isinstance(user.preferences, dict) else {}
    stored = preferences.get(_AUTH_METADATA_KEY, {})
    if not isinstance(stored, dict):
        return 0, {}
    version = stored.get("session_version", 0)
    sessions = stored.get("refresh_sessions", {})
    return (
        version if isinstance(version, int) and version >= 0 else 0,
        sessions if isinstance(sessions, dict) else {},
    )


def _store_auth_metadata(
    user: User,
    version: int,
    sessions: dict[str, dict[str, Any]],
) -> None:
    preferences = dict(user.preferences) if isinstance(user.preferences, dict) else {}
    preferences[_AUTH_METADATA_KEY] = {
        "session_version": version,
        "refresh_sessions": sessions,
    }
    user.preferences = preferences


def _public_preferences(user: User) -> dict[str, Any]:
    preferences = user.preferences if isinstance(user.preferences, dict) else {}
    return {key: value for key, value in preferences.items() if key not in _INTERNAL_PREF_KEYS}


def _serialize_user(user: User) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "email": user.email,
        "name": user.name,
        "avatar_url": user.avatar_url,
        "target_role": user.target_role,
        "target_level": user.target_level,
        "preferences": _public_preferences(user),
        "created_at": user.created_at,
        "updated_at": user.updated_at,
    }


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _success(request: Request, data: Any) -> dict[str, Any]:
    return success_response(data, request_id=request.state.request_id)


def _issue_token_pair(
    user: User,
    *,
    settings: Settings,
    session_version: int,
    sessions: dict[str, dict[str, Any]],
) -> dict[str, str]:
    now = datetime.now(UTC)
    sessions = {
        token_id: session
        for token_id, session in sessions.items()
        if isinstance(session, dict) and float(session.get("expires_at", 0)) > now.timestamp()
    }
    access_token = create_token(
        str(user.id),
        token_type="access",
        session_version=session_version,
        settings=settings,
        now=now,
    )
    refresh_token = create_token(
        str(user.id),
        token_type="refresh",
        session_version=session_version,
        settings=settings,
        now=now,
    )
    refresh_claims = decode_token(
        refresh_token, expected_type="refresh", settings=settings, now=now
    )
    sessions[str(refresh_claims["jti"])] = {
        "digest": _token_digest(refresh_token),
        "expires_at": refresh_claims["exp"],
    }
    _store_auth_metadata(user, session_version, sessions)
    return {"access_token": access_token, "refresh_token": refresh_token}


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise APIError(401, 40101, "请先登录")
    settings = get_settings()
    try:
        claims = decode_token(
            credentials.credentials,
            expected_type="access",
            settings=settings,
        )
        user_id = UUID(str(claims["sub"]))
    except (InvalidTokenError, ValueError) as exc:
        raise APIError(401, 40101, "登录状态已失效，请重新登录") from exc

    user = await db.get(User, user_id)
    if user is None:
        raise APIError(401, 40101, "登录状态已失效，请重新登录")
    session_version, _ = _auth_metadata(user)
    if claims["ver"] != session_version:
        raise APIError(401, 40101, "登录状态已失效，请重新登录")
    return user


async def authenticated_actor(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
) -> AsyncIterator[User]:
    task = None
    if "/interviews/sessions/" in request.url.path and request.method == "POST":
        task = request.path_params.get("session_id")
    with model_scope(user.id):
        async with trial_transport.scope(user.id, task):
            yield user


CurrentUser = Annotated[User, Depends(authenticated_actor)]
Database = Annotated[AsyncSession, Depends(get_db_session)]


@router.post("/register", status_code=201)
async def register(body: RegisterBody, request: Request, db: Database) -> dict[str, Any]:
    await run_in_threadpool(abuse.signup, request, body.email)
    if body.email == _DEMO_EMAIL:
        raise APIError(409, 40901, "该邮箱为演示账号保留")
    existing = await db.scalar(select(User).where(func.lower(User.email) == body.email))
    if existing is not None:
        raise APIError(409, 40901, "该邮箱已注册")
    user = User(
        email=body.email,
        password_hash=hash_password(body.password),
        name=body.name,
        target_role=body.target_role,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise APIError(409, 40901, "该邮箱已注册") from exc
    tokens = _issue_token_pair(user, settings=get_settings(), session_version=0, sessions={})
    await db.commit()
    await db.refresh(user)
    return _success(request, {**tokens, "user": _serialize_user(user)})


@router.post("/login")
async def login(body: LoginBody, request: Request, db: Database) -> dict[str, Any]:
    await abuse.login(request, body.email)
    user = await db.scalar(select(User).where(func.lower(User.email) == body.email))
    if user is None or not verify_password(user.password_hash, body.password):
        raise APIError(401, 40101, "邮箱或密码错误")
    await run_in_threadpool(abuse.success, request)
    version, sessions = _auth_metadata(user)
    tokens = _issue_token_pair(
        user, settings=get_settings(), session_version=version, sessions=sessions
    )
    await db.commit()
    await db.refresh(user)
    return _success(request, {**tokens, "user": _serialize_user(user)})


@router.post("/demo-login")
async def demo_login(request: Request, db: Database) -> dict[str, Any]:
    settings = get_settings()
    if not settings.demo_mode:
        raise APIError(404, 40401, "演示体验暂未开放")
    user = await db.scalar(select(User).where(User.email == _DEMO_EMAIL))
    if user is None:
        raise APIError(404, 40401, "演示账号尚未准备好")
    version, sessions = _auth_metadata(user)
    tokens = _issue_token_pair(user, settings=settings, session_version=version, sessions=sessions)
    await db.commit()
    await db.refresh(user)
    return _success(request, {**tokens, "user": _serialize_user(user)})


@router.post("/refresh")
async def refresh(body: RefreshBody, request: Request, db: Database) -> dict[str, Any]:
    settings = get_settings()
    try:
        claims = decode_token(body.refresh_token, expected_type="refresh", settings=settings)
        user_id = UUID(str(claims["sub"]))
    except (InvalidTokenError, ValueError) as exc:
        raise APIError(401, 40101, "Refresh Token 无效或已过期") from exc

    user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise APIError(401, 40101, "Refresh Token 无效或已过期")
    version, sessions = _auth_metadata(user)
    token_id = str(claims["jti"])
    stored = sessions.get(token_id)
    if (
        claims["ver"] != version
        or not isinstance(stored, dict)
        or not isinstance(stored.get("digest"), str)
        or not hmac.compare_digest(stored["digest"], _token_digest(body.refresh_token))
    ):
        raise APIError(401, 40101, "Refresh Token 无效或已过期")

    sessions.pop(token_id, None)
    tokens = _issue_token_pair(user, settings=settings, session_version=version, sessions=sessions)
    await db.commit()
    return _success(request, tokens)


@router.get("/me")
async def get_me(request: Request, user: CurrentUser) -> dict[str, Any]:
    return _success(request, _serialize_user(user))


@router.patch("/me")
async def patch_me(
    body: ProfilePatchBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    if "preferences" in values:
        incoming = values.pop("preferences")
        if incoming is None:
            incoming = {}
        if any(key in incoming for key in _INTERNAL_PREF_KEYS):
            raise APIError(400, 40001, "偏好设置包含不支持的字段")
        existing_prefs = dict(user.preferences) if isinstance(user.preferences, dict) else {}
        internal_preserved = {
            key: existing_prefs[key] for key in _INTERNAL_PREF_KEYS if key in existing_prefs
        }
        preferences = _public_preferences(user)
        preferences.update(incoming)
        preferences.update(internal_preserved)
        user.preferences = preferences
    for name, value in values.items():
        if name == "name" and value is not None:
            value = value.strip()
            if not value:
                raise APIError(400, 40001, "姓名不能为空")
        setattr(user, name, value)
    await db.commit()
    await db.refresh(user)
    return _success(request, _serialize_user(user))


@router.post("/logout")
async def logout(request: Request, user: CurrentUser, db: Database) -> dict[str, Any]:
    version, _ = _auth_metadata(user)
    _store_auth_metadata(user, version + 1, {})
    await db.commit()
    return _success(request, {"logged_out": True})


router.include_router(trial_api.routes(get_current_user))
