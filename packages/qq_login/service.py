from pathlib import Path
from typing import Any, Protocol

import httpx

from packages.persistence.config import Settings


class QQLoginBroker(Protocol):
    """Host-side login broker contract; implementations must not return secrets."""

    def status(self) -> dict[str, object]: ...

    def start(self) -> dict[str, object]: ...

    def stop(self) -> dict[str, object]: ...

    def prepare(self) -> dict[str, object]: ...

    def cancel(self) -> dict[str, object]: ...

    def test_send(self) -> dict[str, object]: ...

    def qr_image(self) -> bytes | None: ...

    def webui_token(self) -> str | None: ...


class SafeQQLoginBroker:
    """Default-deny broker used unless a reviewed host broker is injected."""

    def status(self) -> dict[str, object]:
        return {
            "state": "unavailable",
            "runtime_available": False,
            "login_state": "unavailable",
            "broker_state": "disabled",
            "test_send_state": "disabled",
            "public_exposure": False,
        }

    def start(self) -> dict[str, object]:
        return self.status()

    def stop(self) -> dict[str, object]:
        return self.status()

    def prepare(self) -> dict[str, object]:
        return self.status()

    def cancel(self) -> dict[str, object]:
        return self.status()

    def test_send(self) -> dict[str, object]:
        return self.status()

    def qr_image(self) -> bytes | None:
        return None

    def webui_token(self) -> str | None:
        return None


class HttpQQLoginBroker:
    """Core-side, secret-safe client for the host broker's fixed API."""

    _ACTION_PATHS = {
        "start": "/qq/runtime/start",
        "stop": "/qq/runtime/stop",
        "prepare": "/qq/login/prepare",
        "cancel": "/qq/login/cancel",
        "test_send": "/qq/message/test-send",
    }
    _STATUS_KEYS = {
        "state", "runtime_state", "runtime_available", "login_state", "qr_available", "expires_at",
        "test_send_available", "test_send_state", "outbound_enabled", "public_exposure", "last_error_category",
    }

    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        transport = httpx.HTTPTransport(uds=settings.qq_broker_socket) if settings.qq_broker_socket else None
        self.client = client or httpx.Client(base_url=settings.qq_broker_url, transport=transport, timeout=settings.qq_broker_timeout_seconds)

    def status(self) -> dict[str, object]:
        if not self.settings.qq_broker_enabled:
            return SafeQQLoginBroker().status()
        try:
            if self.client.get("/health", headers=self._headers()).status_code != 200:
                return self._unavailable("health_failed")
            response = self.client.get("/qq/status", headers=self._headers())
            response.raise_for_status()
            return self._project(response.json())
        except (OSError, httpx.HTTPError, ValueError):
            return self._unavailable("broker_unavailable")

    def start(self) -> dict[str, object]:
        return self._action("start")

    def stop(self) -> dict[str, object]:
        return self._action("stop")

    def prepare(self) -> dict[str, object]:
        return self._action("prepare")

    def cancel(self) -> dict[str, object]:
        return self._action("cancel")

    def test_send(self) -> dict[str, object]:
        return self._action("test_send")

    def qr_image(self) -> bytes | None:
        if not self.settings.qq_broker_enabled:
            return None
        try:
            response = self.client.get("/qq/login/qr", headers=self._headers())
            response.raise_for_status()
            return response.content[:1_048_576] or None
        except (OSError, httpx.HTTPError):
            return None

    def webui_token(self) -> str | None:
        if not self.settings.qq_broker_enabled:
            return None
        try:
            response = self.client.get("/qq/webui/token", headers=self._headers())
            response.raise_for_status()
            payload = response.json()
            token = payload.get("token") if isinstance(payload, dict) else None
            return token if isinstance(token, str) and token else None
        except (OSError, httpx.HTTPError, ValueError):
            return None

    def _action(self, action: str) -> dict[str, object]:
        if not self.settings.qq_broker_enabled:
            return SafeQQLoginBroker().status()
        try:
            response = self.client.post(self._ACTION_PATHS[action], headers=self._headers())
            response.raise_for_status()
            return self._project(response.json())
        except (OSError, httpx.HTTPError, ValueError):
            return self._unavailable("broker_unavailable")

    def _headers(self) -> dict[str, str]:
        token = Path(self.settings.qq_broker_token_file).read_text(encoding="utf-8").strip()
        return {"X-Inaba-Broker-Token": token}

    def _project(self, payload: Any) -> dict[str, object]:
        raw = payload if isinstance(payload, dict) else {}
        safe = {key: raw[key] for key in self._STATUS_KEYS if key in raw}
        safe["broker_state"] = "healthy"
        safe["public_exposure"] = False
        return safe

    @staticmethod
    def _unavailable(category: str) -> dict[str, object]:
        return {
            "state": "unavailable",
            "runtime_available": False,
            "login_state": "unavailable",
            "broker_state": "unavailable",
            "test_send_state": "disabled",
            "public_exposure": False,
            "last_error_category": category,
        }