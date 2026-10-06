from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.bootstrap_admin import bootstrap_admin
from apps.control_api.main import app
from packages.auth import PASSWORD_ALGORITHM, hash_password, verify_password
from packages.persistence.models import AuthSession, User, UserPasswordCredential


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(session, monkeypatch):
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("test-service-token"))
    app.dependency_overrides = {dependencies.get_session: override_session}
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def create_user(session, *, identifier: str, password: str = "test-password", admin: bool = False, disabled: bool = False) -> User:
    user = User(
        display_name="Test user",
        username=identifier,
        email=None,
        auth_type="password",
        is_active=True,
        is_admin=admin,
    )
    session.add(user)
    session.flush()
    session.add(
        UserPasswordCredential(
            user_id=user.id,
            password_hash=hash_password(password),
            password_algorithm=PASSWORD_ALGORITHM,
            disabled=disabled,
        )
    )
    session.commit()
    return user


def test_password_hashing_is_salted_and_rejects_wrong_password() -> None:
    first = hash_password("test-password")
    second = hash_password("test-password")

    assert "test-password" not in first
    assert first != second
    assert verify_password("test-password", first)
    assert not verify_password("wrong-password", first)
    assert not verify_password("test-password", "invalid")
    assert not verify_password("test-password", "pbkdf2_sha256$210000$%%%$%%%")


def test_password_login_creates_a_hash_only_session_and_supports_me_logout(client, session) -> None:
    create_user(session, identifier="password-user")

    response = client.post("/auth/login", json={"identifier": "password-user", "password": "test-password"})

    assert response.status_code == 200
    payload = response.json()
    assert "password" not in payload
    assert "password_hash" not in payload
    token = payload["access_token"]
    stored = session.scalar(select(AuthSession))
    assert stored is not None
    assert stored.token_hash != token
    assert client.get("/me", headers=authorization(token)).json()["username"] == "password-user"
    assert client.post("/auth/logout", headers=authorization(token)).status_code == 204
    assert client.get("/me", headers=authorization(token)).status_code == 401


def test_login_failures_are_indistinguishable_and_disabled_credentials_are_rejected(client, session) -> None:
    create_user(session, identifier="active-user")
    create_user(session, identifier="disabled-user", disabled=True)

    failures = [
        client.post("/auth/login", json={"identifier": "active-user", "password": "wrong-password"}),
        client.post("/auth/login", json={"identifier": "missing-user", "password": "wrong-password"}),
        client.post("/auth/login", json={"identifier": "disabled-user", "password": "test-password"}),
    ]

    assert {(response.status_code, response.json()["detail"]) for response in failures} == {(401, "Invalid credentials")}
    assert session.scalar(select(UserPasswordCredential).where(UserPasswordCredential.user_id == session.scalar(select(User.id).where(User.username == "active-user")))).failed_attempt_count == 1


def test_dev_login_stays_disabled_and_service_token_is_not_a_user_session(client) -> None:
    assert client.post("/auth/dev-login", json={"username": "not-allowed"}).status_code == 404
    assert client.get("/me", headers=authorization("test-service-token")).status_code == 401


def test_admin_permission_remains_user_role_based(client, session) -> None:
    create_user(session, identifier="ordinary-user")
    create_user(session, identifier="admin-user", admin=True)
    ordinary_token = client.post("/auth/login", json={"identifier": "ordinary-user", "password": "test-password"}).json()["access_token"]
    admin_token = client.post("/auth/login", json={"identifier": "admin-user", "password": "test-password"}).json()["access_token"]

    assert client.get("/admin/dialogue-lab/capabilities", headers=authorization(ordinary_token)).status_code == 403
    assert client.get("/admin/dialogue-lab/capabilities", headers=authorization("test-service-token")).status_code == 401
    assert client.get("/admin/dialogue-lab/capabilities", headers=authorization(admin_token)).status_code == 200


def test_bootstrap_admin_dry_run_does_not_write_and_requires_explicit_update(session) -> None:
    bootstrap_admin(
        session,
        identifier="first-admin",
        display_name="First admin",
        password="test-password",
        must_change_password=True,
        allow_existing_update=False,
        dry_run=True,
    )
    assert session.scalar(select(User)) is None

    created = bootstrap_admin(
        session,
        identifier="first-admin",
        display_name="First admin",
        password="test-password",
        must_change_password=True,
        allow_existing_update=False,
        dry_run=False,
    )
    session.commit()
    credential = session.scalar(select(UserPasswordCredential).where(UserPasswordCredential.user_id == created.id))
    assert created.is_admin
    assert credential is not None
    assert credential.password_hash != "test-password"
    assert credential.must_change_password

    with pytest.raises(ValueError, match="Admin already exists"):
        bootstrap_admin(
            session,
            identifier="first-admin",
            display_name=None,
            password="replacement-password",
            must_change_password=False,
            allow_existing_update=False,
            dry_run=False,
        )

    bootstrap_admin(
        session,
        identifier="first-admin",
        display_name=None,
        password="replacement-password",
        must_change_password=False,
        allow_existing_update=True,
        dry_run=False,
    )
    session.commit()
    session.refresh(credential)
    assert verify_password("replacement-password", credential.password_hash)
    assert not credential.must_change_password