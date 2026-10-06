from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.auth import PASSWORD_ALGORITHM, hash_password
from packages.persistence.models import AuthSession, User, UserManagementAuditEvent, UserPasswordCredential


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_user(session, username: str, role: str, password: str = "StrongPassword1") -> User:
    user = User(display_name=username, username=username, auth_type="password", is_active=True, is_admin=role == "admin", role=role)
    session.add(user)
    session.flush()
    session.add(UserPasswordCredential(user_id=user.id, password_hash=hash_password(password), password_algorithm=PASSWORD_ALGORITHM))
    session.commit()
    return user


def login(client: TestClient, username: str, password: str = "StrongPassword1") -> str:
    response = client.post("/auth/login", json={"identifier": username, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_admin_user_management_permissions_and_safe_create(session, monkeypatch) -> None:
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides = {dependencies.get_session: override_session}
    try:
        client = TestClient(app)
        admin = create_user(session, "admin", "admin")
        viewer = create_user(session, "viewer", "viewer")
        admin_token = login(client, admin.username)
        viewer_token = login(client, viewer.username)
        assert client.get("/admin/users").status_code == 401
        assert client.get("/admin/users", headers=authorization(viewer_token)).status_code == 403
        created = client.post("/admin/users", headers=authorization(admin_token), json={"username": "test_rbac_viewer", "display_name": "测试只读", "role": "viewer", "initial_password": "AnotherStrong1", "enabled": True})
        assert created.status_code == 201
        assert "password" not in created.text and "hash" not in created.text
        assert client.post("/admin/users", headers=authorization(admin_token), json={"username": "test_rbac_viewer", "display_name": "重复", "role": "viewer", "initial_password": "AnotherStrong1", "enabled": True}).status_code == 409
        assert client.post("/admin/users", headers=authorization(admin_token), json={"username": "weak", "display_name": "弱", "role": "viewer", "initial_password": "weak-password", "enabled": True}).status_code == 422
        audit = session.scalar(select(UserManagementAuditEvent).where(UserManagementAuditEvent.action == "create"))
        assert audit is not None and "password" not in str(audit.metadata_).lower()
    finally:
        app.dependency_overrides.clear()


def test_last_admin_and_disable_revoke_sessions(session, monkeypatch) -> None:
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides = {dependencies.get_session: override_session}
    try:
        client = TestClient(app)
        admin = create_user(session, "admin", "admin")
        viewer = create_user(session, "viewer", "viewer")
        admin_token = login(client, admin.username)
        viewer_token = login(client, viewer.username)
        assert client.patch(f"/admin/users/{admin.id}/role", headers=authorization(admin_token), json={"role": "viewer", "confirm": True}).status_code == 409
        assert client.patch(f"/admin/users/{admin.id}/status", headers=authorization(admin_token), json={"enabled": False, "confirm": True}).status_code == 409
        assert client.patch(f"/admin/users/{viewer.id}/status", headers=authorization(admin_token), json={"enabled": False, "confirm": True}).status_code == 200
        assert client.get("/me", headers=authorization(viewer_token)).status_code == 401
        assert client.post("/auth/login", json={"identifier": "viewer", "password": "StrongPassword1"}).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_password_reset_revokes_sessions_and_never_returns_password(session, monkeypatch) -> None:
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides = {dependencies.get_session: override_session}
    try:
        client = TestClient(app)
        admin = create_user(session, "admin", "admin")
        operator = create_user(session, "operator", "operator")
        admin_token = login(client, admin.username)
        operator_token = login(client, operator.username)
        response = client.post(f"/admin/users/{operator.id}/reset-password", headers=authorization(admin_token), json={"new_password": "ChangedStrong1", "revoke_sessions": True, "confirm": True})
        assert response.status_code == 204 and "ChangedStrong1" not in response.text
        assert client.get("/me", headers=authorization(operator_token)).status_code == 401
        assert client.post("/auth/login", json={"identifier": "operator", "password": "StrongPassword1"}).status_code == 401
        assert client.post("/auth/login", json={"identifier": "operator", "password": "ChangedStrong1"}).status_code == 200
        assert session.scalar(select(AuthSession).where(AuthSession.user_id == operator.id, AuthSession.revoked_at.is_not(None))) is not None
    finally:
        app.dependency_overrides.clear()