import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import User
from app.seeds.demo_seed import DEMO_EMAIL, DEMO_PASSWORD


def assert_envelope(response, *, code: int) -> dict:
    body = response.json()
    assert set(body) == {"code", "message", "data", "request_id"}
    assert body["code"] == code
    assert isinstance(body["request_id"], str) and body["request_id"]
    return body


async def register(client: AsyncClient, *, email: str = "user@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "CorrectHorse123",
            "name": "Lin",
            "target_role": "Backend Engineer",
        },
    )
    return response.json()["data"]


@pytest.mark.asyncio
async def test_register_and_login_success(client: AsyncClient, db_session: AsyncSession) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "User@Example.com",
            "password": "CorrectHorse123",
            "name": "Lin",
            "target_role": "Backend Engineer",
        },
    )

    assert response.status_code == 201
    body = assert_envelope(response, code=0)
    assert set(body["data"]) == {"access_token", "refresh_token", "user"}
    assert body["data"]["user"]["email"] == "user@example.com"
    user = await db_session.get(User, body["data"]["user"]["id"])
    assert user is not None
    assert user.password_hash != "CorrectHorse123"
    assert user.password_hash.startswith("$argon2id$")
    assert "__lockoffer_auth" not in body["data"]["user"]["preferences"]

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "CorrectHorse123"},
    )
    assert login.status_code == 200
    login_data = assert_envelope(login, code=0)["data"]
    assert login_data["user"]["id"] == body["data"]["user"]["id"]
    assert (
        jwt.decode(
            login_data["access_token"],
            get_settings().secret_key.get_secret_value(),
            algorithms=["HS256"],
        )["typ"]
        == "access"
    )


@pytest.mark.asyncio
async def test_register_duplicate_email_returns_409(client: AsyncClient) -> None:
    await register(client)

    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "USER@example.com",
            "password": "CorrectHorse123",
            "name": "Another",
        },
    )

    assert response.status_code == 409
    assert_envelope(response, code=40901)


@pytest.mark.asyncio
async def test_weak_password_rejected_400(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "password": "short", "name": "Weak"},
    )

    assert response.status_code == 400
    assert_envelope(response, code=40001)


@pytest.mark.asyncio
async def test_refresh_token_rotation_rejects_reuse_and_invalid_tokens(
    client: AsyncClient,
) -> None:
    original = await register(client)

    rotated = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": original["refresh_token"]}
    )

    assert rotated.status_code == 200
    rotated_data = assert_envelope(rotated, code=0)["data"]
    assert set(rotated_data) == {"access_token", "refresh_token"}
    assert rotated_data["refresh_token"] != original["refresh_token"]
    reuse = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": original["refresh_token"]}
    )
    invalid = await client.post("/api/v1/auth/refresh", json={"refresh_token": "forged"})
    assert reuse.status_code == invalid.status_code == 401
    assert_envelope(reuse, code=40101)
    assert_envelope(invalid, code=40101)


@pytest.fixture
async def demo_user(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> User:
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    demo = User(
        email=DEMO_EMAIL,
        password_hash=hash_password(DEMO_PASSWORD),
        name="林知远",
        preferences={"language": "zh-CN", "theme": "atelier"},
    )
    db_session.add(demo)
    await db_session.commit()
    return demo


@pytest.mark.asyncio
async def test_demo_login_returns_seeded_user(client: AsyncClient, demo_user: User) -> None:
    response = await client.post("/api/v1/auth/demo-login")

    assert response.status_code == 200
    data = assert_envelope(response, code=0)["data"]
    assert data["user"]["id"] == str(demo_user.id)
    assert data["user"]["email"] == "demo@lockoffer.ai"
    profile = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"}
    )
    assert profile.status_code == 200
    assert assert_envelope(profile, code=0)["data"]["email"] == "demo@lockoffer.ai"


@pytest.mark.parametrize("enabled", [True, False])
async def test_unseeded_demo_address_is_reserved(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", enabled)
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": DEMO_EMAIL.upper(), "password": "CorrectHorse123", "name": "Lin"},
    )
    assert response.status_code == 409
    assert_envelope(response, code=40901)
    assert (await client.post("/api/v1/auth/demo-login")).status_code == 404


async def test_disabling_demo_blocks_password_login_and_existing_sessions(
    client: AsyncClient, demo_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    credentials = {"email": demo_user.email.upper(), "password": DEMO_PASSWORD}
    login = await client.post("/api/v1/auth/login", json=credentials)
    assert login.status_code == 200
    session = assert_envelope(login, code=0)["data"]
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    monkeypatch.setattr(get_settings(), "demo_mode", False)
    disabled = await client.post("/api/v1/auth/demo-login")
    assert disabled.status_code == 404
    assert_envelope(disabled, code=40401)
    for response in (
        await client.post("/api/v1/auth/login", json=credentials),
        await client.get("/api/v1/auth/me", headers=headers),
        await client.post("/api/v1/auth/refresh", json={"refresh_token": session["refresh_token"]}),
    ):
        assert response.status_code == 401
        assert_envelope(response, code=40101)

    personal = await register(client)
    response = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": personal["refresh_token"]}
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_protected_route_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert_envelope(response, code=40101)


@pytest.mark.asyncio
async def test_profile_patch_preserves_private_auth_metadata(client: AsyncClient) -> None:
    data = await register(client)
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    updated = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"target_level": "senior", "preferences": {"theme": "atelier-dark"}},
    )

    assert updated.status_code == 200
    profile = assert_envelope(updated, code=0)["data"]
    assert profile["target_level"] == "senior"
    assert profile["preferences"] == {"theme": "atelier-dark"}
    refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": data["refresh_token"]}
    )
    assert refresh.status_code == 200


@pytest.mark.asyncio
async def test_legacy_unspecified_level_saves_auto_without_changing_new_account_default(
    client: AsyncClient, api_user: User
) -> None:
    assert api_user.target_level == "junior"
    path = "/api/v1/auth/me"
    legacy = await client.patch(path, json={"target_level": None})
    assert legacy.status_code == 200
    assert assert_envelope(legacy, code=0)["data"]["target_level"] == "auto"
    renamed = await client.patch(path, json={"name": "学员"})
    assert assert_envelope(renamed, code=0)["data"]["target_level"] == "auto"
    assert assert_envelope(await client.get(path), code=0)["data"]["target_level"] == "auto"


@pytest.mark.asyncio
async def test_logout_invalidates_access_and_refresh_tokens(client: AsyncClient) -> None:
    data = await register(client)
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    logout = await client.post("/api/v1/auth/logout", headers=headers)

    assert logout.status_code == 200
    assert_envelope(logout, code=0)
    old_access = await client.get("/api/v1/auth/me", headers=headers)
    old_refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": data["refresh_token"]}
    )
    assert old_access.status_code == old_refresh.status_code == 401
    assert_envelope(old_access, code=40101)
    assert_envelope(old_refresh, code=40101)
