from datetime import UTC, datetime
from typing import Literal

from sqlalchemy.orm import Session

from packages.persistence.models import AdminOperationAuditEvent, User
from packages.qq_login.service import QQLoginBroker
from packages.schemas.qq_login import QQLoginAction, QQLoginActionRead, QQLoginActionRequest, QQLoginStatusRead


CONFIRM_PHRASES: dict[QQLoginAction, str] = {
    "start": "START QQ LOGIN RUNTIME",
    "stop": "STOP QQ LOGIN RUNTIME",
    "prepare": "PREPARE QQ LOGIN",
    "cancel": "CANCEL QQ LOGIN",
    "test_send": "SEND QQ CANARY TEST",
}
STATES = {"unavailable", "not_configured", "stopped", "starting", "ready", "login_pending", "authenticated", "failed"}
LOGIN_STATES = {"unavailable", "idle", "pending", "authenticated", "expired", "failed"}


class QQLoginError(Exception):
    pass


def _status(raw: dict[str, object]) -> QQLoginStatusRead:
    state = raw.get("state")
    login_state = raw.get("login_state")
    return QQLoginStatusRead(
        state=state if state in STATES else "unavailable",
        runtime_available=bool(raw.get("runtime_available")),
        login_state=login_state if login_state in LOGIN_STATES else "unavailable",
        qr_available=bool(raw.get("qr_available")),
        expires_at=raw.get("expires_at") if isinstance(raw.get("expires_at"), datetime) else None,
        test_send_available=bool(raw.get("test_send_available")),
        broker_state=raw.get("broker_state") if raw.get("broker_state") in {"disabled", "unavailable", "healthy"} else "unavailable",
        test_send_state=raw.get("test_send_state") if raw.get("test_send_state") in {"disabled", "not_configured", "ready"} else "disabled",
        outbound_enabled=bool(raw.get("outbound_enabled")),
        public_exposure=False,
        last_error_category=raw.get("last_error_category") if isinstance(raw.get("last_error_category"), str) else None,
    )


class QQLoginService:
    def __init__(self, session: Session, broker: QQLoginBroker):
        self.session = session
        self.broker = broker

    def status(self) -> QQLoginStatusRead:
        return _status(self.broker.status())

    def qr_image(self) -> bytes | None:
        if not self.status().qr_available:
            return None
        return self.broker.qr_image()

    def webui_token(self) -> str | None:
        return self.broker.webui_token()

    def action(self, actor: User, action: QQLoginAction, request: QQLoginActionRequest) -> QQLoginActionRead:
        if request.confirm_phrase != CONFIRM_PHRASES[action]:
            status = self.status()
            self._audit(actor, action, "rejected", request, False, status)
            self.session.commit()
            return QQLoginActionRead(action=action, result="rejected", request_id=request.request_id, confirmation_matched=False, status=status)
        try:
            status = _status(getattr(self.broker, action)())
            result: Literal["success", "unavailable"] = "unavailable" if status.state == "unavailable" else "success"
            self._audit(actor, action, result, request, True, status)
            self.session.commit()
            return QQLoginActionRead(action=action, result=result, request_id=request.request_id, confirmation_matched=True, status=status)
        except Exception as exc:
            self._audit(actor, action, "failed", request, True, self.status())
            self.session.commit()
            raise QQLoginError("QQ login broker failed") from exc

    def _audit(self, actor: User, action: QQLoginAction, result: str, request: QQLoginActionRequest, confirmation_matched: bool, status: QQLoginStatusRead) -> None:
        self.session.add(AdminOperationAuditEvent(
            actor_user_id=actor.id,
            action=f"qq_login.{action}",
            target="qq_login",
            result=result,
            request_id=request.request_id,
            confirmation_matched=confirmation_matched,
            redacted_summary=f"QQ login state: {status.state}",
            metadata_={"reason_present": bool(request.reason), "recorded_at": datetime.now(UTC).isoformat()},
        ))