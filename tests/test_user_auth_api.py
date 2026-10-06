from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.persistence.models import AuthSession, Message


@pytest.fixture
def client(session, monkeypatch):
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    app.dependency_overrides[dependencies.get_session] = override_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def login(client: TestClient, username: str) -> str:
    response = client.post("/auth/dev-login", json={"username": username})

    assert response.status_code == 200
    assert response.json()["user"]["username"] == username
    return response.json()["access_token"]


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_dev_login_is_disabled_by_default(session, monkeypatch) -> None:
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides[dependencies.get_session] = override_session
    try:
        response = TestClient(app).post("/auth/dev-login", json={"username": "dev-user"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


def test_dev_login_stores_only_a_token_hash_and_me_returns_user(client, session) -> None:
    token = login(client, "dev-user")
    stored = session.scalar(select(AuthSession))

    assert stored is not None
    assert stored.token_hash != token
    assert len(stored.token_hash) == 64
    assert client.get("/me", headers=authorization(token)).json()["username"] == "dev-user"


def test_revoked_and_expired_user_tokens_are_rejected(client, session) -> None:
    token = login(client, "revoked-user")

    assert client.post("/auth/logout", headers=authorization(token)).status_code == 204
    assert client.get("/me", headers=authorization(token)).status_code == 401

    expired_token = login(client, "expired-user")
    expired_session = session.scalar(select(AuthSession).where(AuthSession.token_hash == dependencies.hash_auth_token(expired_token)))
    assert expired_session is not None
    expired_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    assert client.get("/me", headers=authorization(expired_token)).status_code == 401


def test_user_and_service_tokens_cannot_cross_boundaries(client) -> None:
    user_token = login(client, "boundary-user")

    assert client.get("/me", headers=authorization("service-token")).status_code == 401
    assert client.post("/api/workers/register", headers=authorization(user_token), json={}).status_code == 401


def test_user_session_ownership_and_message_history(client, session) -> None:
    user_a_token = login(client, "user-a")
    user_b_token = login(client, "user-b")

    created = client.post("/user/sessions", headers=authorization(user_a_token), json={"title": "My session"})

    assert created.status_code == 201
    session_id = created.json()["id"]
    assert created.json()["channel"] == "web"
    assert created.json()["title"] == "My session"
    assert client.get("/user/sessions").status_code == 401
    assert [item["id"] for item in client.get("/user/sessions", headers=authorization(user_a_token)).json()] == [session_id]
    assert client.get(f"/user/sessions/{session_id}", headers=authorization(user_b_token)).status_code == 404

    session.add(Message(session_id=session_id, role="assistant", content="Owned history", trace_id=None))
    session.commit()

    messages = client.get(f"/user/sessions/{session_id}/messages", headers=authorization(user_a_token))
    assert messages.status_code == 200
    assert [item["content"] for item in messages.json()] == ["Owned history"]
    assert client.get(f"/user/sessions/{session_id}/messages", headers=authorization(user_b_token)).status_code == 404