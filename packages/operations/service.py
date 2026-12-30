import re
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.orm import Session

from packages.persistence.models import AdminOperationAuditEvent, User
from packages.schemas.operations import OperationAction, OperationRequest, OperationResultRead


CONFIRM_PHRASES: dict[OperationAction, str] = {
    "napcat.start": "START NAPCAT CANARY",
    "napcat.stop": "STOP NAPCAT CANARY",
    "napcat.login_gateway.create": "CREATE TEMP LOGIN GATEWAY",
    "napcat.login_gateway.close": "CLOSE TEMP LOGIN GATEWAY",
}

SENSITIVE_KEY = re.compile(r"password|token|secret|cookie|session|authorization|bearer|private.?key|api.?key|db.?url|qq|group", re.IGNORECASE)
SENSITIVE_VALUE = re.compile(r"(?i)(bearer\s+\S+|(?:password|token|secret|cookie|session|authorization|api.?key|private.?key|db.?url)\s*[:=]\s*\S+|\b\d{5,12}\b)")


class OperationsError(Exception):
    pass


class OperationConfirmationError(OperationsError):
    pass


class OperationsRunner(Protocol):
    def read(self, action: str) -> dict[str, Any]: ...

    def write(self, action: OperationAction) -> dict[str, Any]: ...


class SafeOperationsRunner:
    """Production default: reports unavailable and never executes host commands."""

    def read(self, action: str) -> dict[str, Any]:
        return {"state": "unavailable", "action": action}

    def write(self, action: OperationAction) -> dict[str, Any]:
        return {"state": "unavailable", "action": action}


def redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "<REDACTED>" if SENSITIVE_KEY.search(str(key)) else redact_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return SENSITIVE_VALUE.sub("<REDACTED>", value)
    return value


def _summary(value: dict[str, Any]) -> str:
    safe = redact_value(value)
    state = safe.get("state", "unknown") if isinstance(safe, dict) else "unknown"
    return f"operation state: {state}"


class OperationsService:
    def __init__(self, session: Session, runner: OperationsRunner):
        self.session = session
        self.runner = runner

    def status(self) -> dict[str, object]:
        return {
            "system": redact_value(self.runner.read("system.status")),
            "napcat": redact_value(self.runner.read("napcat.status")),
            "release": redact_value(self.runner.read("release.status")),
        }

    def read(self, action: str) -> dict[str, Any]:
        return redact_value(self.runner.read(action))

    def write(self, actor: User, action: OperationAction, request: OperationRequest) -> OperationResultRead:
        matched = request.confirm_phrase == CONFIRM_PHRASES[action]
        if not matched:
            self._audit(actor, action, "napcat", "rejected", request, False, "confirmation rejected")
            self.session.commit()
            raise OperationConfirmationError("Confirmation phrase rejected")
        try:
            raw = self.runner.write(action)
            safe = redact_value(raw)
            state = safe.get("state")
            if state == "success":
                result = "success"
            elif state == "unavailable" or state == "candidate":
                result = "unavailable"
            else:
                result = "failed"
            summary = _summary(safe)
            self._audit(actor, action, "napcat", result, request, True, summary)
            self.session.commit()
            return OperationResultRead(
                action=action,
                target="napcat",
                result=result,
                request_id=request.request_id,
                confirmation_matched=True,
                redacted_summary=summary,
                credential_generated=bool(safe.get("credential_generated")) if action == "napcat.login_gateway.create" else None,
                expires_at=safe.get("expires_at"),
            )
        except OperationsError:
            raise
        except Exception:
            self._audit(actor, action, "napcat", "failed", request, True, "operation failed")
            self.session.commit()
            raise OperationsError("Operation failed")

    def _audit(
        self,
        actor: User,
        action: str,
        target: str,
        result: str,
        request: OperationRequest,
        confirmation_matched: bool,
        summary: str,
    ) -> None:
        self.session.add(
            AdminOperationAuditEvent(
                actor_user_id=actor.id,
                action=action,
                target=target,
                result=result,
                request_id=request.request_id,
                confirmation_matched=confirmation_matched,
                redacted_summary=str(redact_value(summary)),
                metadata_={"reason_present": bool(request.reason), "recorded_at": datetime.now(UTC).isoformat()},
            )
        )