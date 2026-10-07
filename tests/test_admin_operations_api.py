from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.auth import PASSWORD_ALGORITHM, hash_password
from packages.operations import OperationsService, SafeOperationsRunner
from packages.persistence.models import AdminOperationAuditEvent, User, UserPasswordCredential


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class FakeOperationsRunner:
    def __init__(self) -> None:
        self.writes: list[str] = []

    def read(self, action: str) -> dict[str, object]:
        if action == "reports.list":
            return {"reports": [{"name": "health", "token": "must-not-leak"}]}
        return {"state": "ready", "action": action, "authorization": "Bearer must-not-leak"}

    def write(self, action: str) -> dict[str, object]:
        self.writes.append(action)
        result: dict[str, object] = {"state": "ready", "token": "must-not-leak"}
        if action == "napcat.login_gateway.create":
            result.update({"credential_generated": True, "expires_at": datetime.now(UTC) + timedelta(minutes=5)})
        return result


def create_user(session, username: str, role: str) -> User:
    user = User(display_name=username, username=username, auth_type="password", is_active=True, is_admin=role == "admin", role=role)
    session.add(user)
    session.flush()
    session.add(UserPasswordCredential(user_id=user.id, password_hash=hash_password("StrongPassword1"), password_algorithm=PASSWORD_ALGORITHM))
    session.commit()
    return user


def login(client: TestClient, username: str) -> str:
    response = client.post("/auth/login", json={"identifier": username, "password": "StrongPassword1"})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_admin_operations_are_allowlisted_audited_and_redacted(session, monkeypatch) -> None:
    def override_session():
        yield session

    fake_runner = FakeOperationsRunner()

    def override_operations() -> OperationsService:
        return OperationsService(session, fake_runner)

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides = {dependencies.get_session: override_session, dependencies.get_operations_service: override_operations}
    try:
        client = TestClient(app)
        admin = create_user(session, "admin", "admin")
        viewer = create_user(session, "viewer", "viewer")
        admin_token = login(client, admin.username)
        viewer_token = login(client, viewer.username)
        assert client.get("/admin/operations/status").status_code == 401
        assert client.get("/admin/operations/status", headers=authorization(viewer_token)).status_code == 403
        status = client.get("/admin/operations/status", headers=authorization(admin_token))
        assert status.status_code == 200 and "must-not-leak" not in status.text
        reports = client.get("/admin/operations/reports", headers=authorization(admin_token))
        assert reports.status_code == 200 and "must-not-leak" not in reports.text
        rejected = client.post("/admin/operations/napcat/start", headers=authorization(admin_token), json={"confirm_phrase": "wrong", "request_id": "req-rejected"})
        assert rejected.status_code == 422 and fake_runner.writes == []
        injected = client.post("/admin/operations/napcat/start", headers=authorization(admin_token), json={"confirm_phrase": "START NAPCAT CANARY", "request_id": "req-injected", "command": "arbitrary"})
        assert injected.status_code == 422 and fake_runner.writes == []
        started = client.post("/admin/operations/napcat/start", headers=authorization(admin_token), json={"confirm_phrase": "START NAPCAT CANARY", "request_id": "req-start", "reason": "canary check"})
        assert started.status_code == 200 and started.json()["result"] == "success"
        stopped = client.post("/admin/operations/napcat/stop", headers=authorization(admin_token), json={"confirm_phrase": "STOP NAPCAT CANARY", "request_id": "req-stop"})
        assert stopped.status_code == 200 and stopped.json()["action"] == "napcat.stop"
        gateway = client.post("/admin/operations/napcat/login-gateway/create", headers=authorization(admin_token), json={"confirm_phrase": "CREATE TEMP LOGIN GATEWAY", "request_id": "req-gateway"})
        assert gateway.status_code == 200 and gateway.json()["credential_generated"] is True
        closed = client.post("/admin/operations/napcat/login-gateway/close", headers=authorization(admin_token), json={"confirm_phrase": "CLOSE TEMP LOGIN GATEWAY", "request_id": "req-close"})
        assert closed.status_code == 200 and closed.json()["action"] == "napcat.login_gateway.close"
        audits = session.scalars(select(AdminOperationAuditEvent).order_by(AdminOperationAuditEvent.created_at)).all()
        assert [audit.result for audit in audits] == ["rejected", "success", "success", "success", "success"]
        assert all("must-not-leak" not in str(audit.metadata_).lower() for audit in audits)
    finally:
        app.dependency_overrides.clear()


def test_default_runner_never_executes_operations(session) -> None:
    service = OperationsService(session, SafeOperationsRunner())
    assert service.read("napcat.status")["state"] == "unavailable"