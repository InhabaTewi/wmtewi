from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.auth import PASSWORD_ALGORITHM, hash_password
from packages.persistence.models import AdminOperationAuditEvent, User, UserPasswordCredential
from packages.qq_login import QQLoginService


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class FakeQQLoginBroker:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.pending = False

    def status(self) -> dict[str, object]:
        return {
            "state": "login_pending" if self.pending else "ready",
            "runtime_available": True,
            "login_state": "pending" if self.pending else "idle",
            "qr_available": self.pending,
            "test_send_available": True,
            "qq_token": "must-not-leak",
            "session_cookie": "must-not-leak",
        }

    def start(self) -> dict[str, object]:
        self.calls.append("start")
        return self.status()

    def prepare(self) -> dict[str, object]:
        self.calls.append("prepare")
        self.pending = True
        return self.status()

    def cancel(self) -> dict[str, object]:
        self.calls.append("cancel")
        self.pending = False
        return self.status()

    def test_send(self) -> dict[str, object]:
        self.calls.append("test_send")
        return self.status()

    def qr_image(self) -> bytes | None:
        return b"fake-png"


def _user(session, username: str, admin: bool) -> User:
    user = User(display_name=username, username=username, auth_type="password", is_active=True, is_admin=admin, role="admin" if admin else "viewer")
    session.add(user)
    session.flush()
    session.add(UserPasswordCredential(user_id=user.id, password_hash=hash_password("StrongPassword1"), password_algorithm=PASSWORD_ALGORITHM))
    session.commit()
    return user


def _login(client: TestClient, username: str) -> str:
    response = client.post("/auth/login", json={"identifier": username, "password": "StrongPassword1"})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_qq_login_is_admin_only_redacted_and_audited(session, monkeypatch) -> None:
    def override_session():
        yield session

    broker = FakeQQLoginBroker()

    def override_qq_login() -> QQLoginService:
        return QQLoginService(session, broker)

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides = {dependencies.get_session: override_session, dependencies.get_qq_login_service: override_qq_login}
    try:
        client = TestClient(app)
        admin = _user(session, "qq-admin", True)
        viewer = _user(session, "qq-viewer", False)
        admin_token = _login(client, admin.username)
        viewer_token = _login(client, viewer.username)

        assert client.get("/admin/dialogue-lab/qq-login").status_code == 401
        assert client.get("/admin/dialogue-lab/qq-login", headers=authorization(viewer_token)).status_code == 403
        status = client.get("/admin/dialogue-lab/qq-login", headers=authorization(admin_token))
        assert status.status_code == 200
        assert status.json() == {
            "state": "ready",
            "runtime_available": True,
            "login_state": "idle",
            "qr_available": False,
            "expires_at": None,
            "test_send_available": True,
            "broker_state": "unavailable",
            "test_send_state": "disabled",
            "outbound_enabled": False,
            "public_exposure": False,
            "last_error_category": None,
        }
        assert "must-not-leak" not in status.text

        rejected = client.post("/admin/dialogue-lab/qq-login/prepare", headers=authorization(admin_token), json={"confirm_phrase": "wrong", "request_id": "qq-rejected"})
        assert rejected.status_code == 200 and rejected.json()["result"] == "rejected"
        assert broker.calls == []
        prepared = client.post("/admin/dialogue-lab/qq-login/prepare", headers=authorization(admin_token), json={"confirm_phrase": "PREPARE QQ LOGIN", "request_id": "qq-prepare", "reason": "canary login"})
        assert prepared.status_code == 200 and prepared.json()["status"]["qr_available"] is True
        qr = client.get("/admin/dialogue-lab/qq-login/qr", headers=authorization(admin_token))
        assert qr.status_code == 200 and qr.content == b"fake-png"
        assert qr.headers["cache-control"] == "no-store, private"
        audits = session.scalars(select(AdminOperationAuditEvent).where(AdminOperationAuditEvent.target == "qq_login").order_by(AdminOperationAuditEvent.created_at)).all()
        assert [audit.action for audit in audits] == ["qq_login.prepare", "qq_login.prepare"]
        assert all("must-not-leak" not in str(audit.metadata_) + audit.redacted_summary for audit in audits)
    finally:
        app.dependency_overrides.clear()