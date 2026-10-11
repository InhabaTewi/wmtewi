import os
import secrets
import subprocess
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx


@dataclass(frozen=True)
class BrokerSettings:
    token_file: Path
    runtime_container: str = "inaba-napcat-canary-login"
    napcat_web_url: str = "http://127.0.0.1:16099/api"
    napcat_webui_config: Path | None = None
    test_send_enabled: bool = False
    test_target: str | None = None
    allow_stop: bool = False

    @classmethod
    def from_environment(cls) -> "BrokerSettings":
        return cls(
            token_file=Path(os.environ.get("QQ_BROKER_TOKEN_FILE", "/run/inaba/qq-login-broker.token")),
            runtime_container=os.environ.get("QQ_BROKER_RUNTIME_CONTAINER", "inaba-napcat-canary-login"),
            napcat_web_url=os.environ.get("QQ_BROKER_NAPCAT_WEB_URL", "http://127.0.0.1:16099/api"),
            napcat_webui_config=Path(value) if (value := os.environ.get("QQ_BROKER_NAPCAT_WEBUI_CONFIG")) else None,
            test_send_enabled=os.environ.get("QQ_TEST_SEND_ENABLED", "false").lower() == "true",
            test_target=os.environ.get("QQ_TEST_SEND_TARGET") or None,
            allow_stop=os.environ.get("QQ_BROKER_ALLOW_STOP", "false").lower() == "true",
        )


class CommandRunner(Protocol):
    def run(self, arguments: list[str]) -> subprocess.CompletedProcess[str]: ...


class PodmanRunner:
    def run(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(arguments, check=False, capture_output=True, text=True, timeout=20)


def _safe_status(
    *,
    runtime_state: str,
    login_state: str,
    qr_available: bool = False,
    test_send_state: str = "not_configured",
    last_error_category: str | None = None,
) -> dict[str, object]:
    return {
        "state": "authenticated" if login_state == "authenticated" else "login_pending" if login_state == "pending" else runtime_state,
        "runtime_state": runtime_state,
        "runtime_available": runtime_state == "ready",
        "login_state": login_state,
        "qr_available": qr_available,
        "test_send_available": test_send_state == "ready" and login_state == "authenticated",
        "test_send_state": test_send_state,
        "outbound_enabled": test_send_state == "ready",
        "public_exposure": False,
        "last_error_category": last_error_category,
    }


class NapCatController:
    """Fixed-function controller; it never accepts a shell command or identifier from callers."""

    def __init__(self, settings: BrokerSettings, runner: CommandRunner | None = None, client: httpx.Client | None = None):
        self.settings = settings
        self.runner = runner or PodmanRunner()
        self.client = client or httpx.Client(timeout=5.0, follow_redirects=False)
        self._qr_url: str | None = None
        self._webui_credential: str | None = None
        self._cancelled = False

    def health(self) -> dict[str, object]:
        status = self.status()
        return {"status": "ok", "runtime_state": status["runtime_state"], "public_exposure": False}

    def webui_token(self) -> str | None:
        if self.settings.napcat_webui_config is None:
            return None
        config = json.loads(self.settings.napcat_webui_config.read_text(encoding="utf-8"))
        token = config.get("token")
        return token if isinstance(token, str) and token else None

    def status(self) -> dict[str, object]:
        runtime_state = self._runtime_state()
        if runtime_state != "ready":
            return _safe_status(runtime_state=runtime_state, login_state="idle", test_send_state=self._test_send_state())
        try:
            data = self._napcat_post("/QQLogin/CheckLoginStatus")
        except httpx.HTTPError:
            return _safe_status(runtime_state="ready", login_state="idle", test_send_state=self._test_send_state(), last_error_category="napcat_unreachable")
        if bool(data.get("isLogin")) and bool(data.get("coreReady")):
            self._qr_url = None
            return _safe_status(runtime_state="ready", login_state="authenticated", test_send_state=self._test_send_state())
        qr_url = data.get("qrcodeurl")
        if isinstance(qr_url, str) and qr_url and not self._cancelled:
            self._qr_url = qr_url
        pending = (bool(self._qr_url) or self._cached_qr_image() is not None) and not self._cancelled
        return _safe_status(runtime_state="ready", login_state="pending" if pending else "idle", qr_available=pending, test_send_state=self._test_send_state(), last_error_category=self._error_category(data.get("loginError")))

    def start(self) -> dict[str, object]:
        state = self._runtime_state()
        if state == "not_configured":
            return _safe_status(runtime_state=state, login_state="idle", test_send_state=self._test_send_state())
        if state == "stopped":
            started = self.runner.run(["/usr/bin/podman", "start", "--", self.settings.runtime_container])
            if started.returncode != 0:
                return _safe_status(runtime_state="stopped", login_state="idle", test_send_state=self._test_send_state(), last_error_category="runtime_start_failed")
        return self.status()

    def stop(self) -> dict[str, object]:
        if not self.settings.allow_stop:
            return _safe_status(runtime_state=self._runtime_state(), login_state="idle", test_send_state=self._test_send_state(), last_error_category="stop_disabled")
        if self._runtime_state() == "ready":
            self.runner.run(["/usr/bin/podman", "stop", "--time", "20", "--", self.settings.runtime_container])
        self._qr_url = None
        self._cancelled = True
        return self.status()

    def prepare(self) -> dict[str, object]:
        if self._runtime_state() != "ready":
            return self.status()
        self._cancelled = False
        try:
            data = self._napcat_post("/QQLogin/RefreshQRcode")
        except httpx.HTTPError:
            return _safe_status(runtime_state="ready", login_state="idle", test_send_state=self._test_send_state(), last_error_category="qr_unavailable")
        qr_url = data.get("qrcodeurl")
        self._qr_url = qr_url if isinstance(qr_url, str) and qr_url else None
        return self.status()

    def qr_image(self) -> bytes | None:
        if self._cancelled:
            return None
        if self._qr_url and urlparse(self._qr_url).scheme == "https":
            try:
                response = self.client.get(self._qr_url)
                response.raise_for_status()
                image = response.content[:1_048_576]
                if image.startswith(b"\x89PNG\r\n\x1a\n"):
                    return image
            except httpx.HTTPError:
                pass
        return self._cached_qr_image()

    def _cached_qr_image(self) -> bytes | None:
        cached = subprocess.run(
            ["/usr/bin/podman", "exec", "--", self.settings.runtime_container, "cat", "/app/napcat/cache/qrcode.png"],
            check=False,
            capture_output=True,
            timeout=10,
        ).stdout[:1_048_576]
        return cached if cached.startswith(b"\x89PNG\r\n\x1a\n") else None

    def cancel(self) -> dict[str, object]:
        self._qr_url = None
        self._cancelled = True
        return self.status()

    def test_send(self) -> dict[str, object]:
        current = self.status()
        if current["login_state"] != "authenticated" or self._test_send_state() != "ready":
            return current
        try:
            self._napcat_post("/send_private_msg", {"user_id": int(self.settings.test_target or "0"), "message": "Inaba QQ broker canary"})
        except (ValueError, httpx.HTTPError):
            return _safe_status(runtime_state="ready", login_state="authenticated", test_send_state="ready", last_error_category="test_send_failed")
        return _safe_status(runtime_state="ready", login_state="authenticated", test_send_state="ready")

    def _runtime_state(self) -> str:
        inspected = self.runner.run(["/usr/bin/podman", "inspect", "--format", "{{.State.Running}}", "--", self.settings.runtime_container])
        if inspected.returncode != 0:
            return "not_configured"
        return "ready" if inspected.stdout.strip() == "true" else "stopped"

    def _napcat_post(self, path: str, payload: dict[str, object] | None = None) -> dict[str, Any]:
        response = self.client.post(f"{self.settings.napcat_web_url.rstrip('/')}{path}", json=payload or {}, headers=self._napcat_headers())
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            return {}
        data = body.get("data", body)
        return data if isinstance(data, dict) else {}

    def _napcat_headers(self) -> dict[str, str]:
        if self._webui_credential is None:
            if self.settings.napcat_webui_config is None:
                return {}
            config = json.loads(self.settings.napcat_webui_config.read_text(encoding="utf-8"))
            token = config.get("token")
            if not isinstance(token, str) or not token:
                return {}
            digest = hashlib.sha256(f"{token}.napcat".encode()).hexdigest()
            response = self.client.post(f"{self.settings.napcat_web_url.rstrip('/')}/auth/login", json={"hash": digest, "totpCode": ""})
            response.raise_for_status()
            body = response.json()
            data = body.get("data", {}) if isinstance(body, dict) else {}
            credential = data.get("Credential") if isinstance(data, dict) else None
            if not isinstance(credential, str) or not credential:
                return {}
            self._webui_credential = credential
        return {"Authorization": f"Bearer {self._webui_credential}"}

    def _test_send_state(self) -> str:
        if not self.settings.test_send_enabled:
            return "disabled"
        return "ready" if self.settings.test_target else "not_configured"

    @staticmethod
    def _error_category(value: object) -> str | None:
        return "login_failed" if isinstance(value, str) and value else None


class BrokerAuthenticator:
    def __init__(self, token_file: Path):
        self.token_file = token_file

    def valid(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        try:
            expected = self.token_file.read_text(encoding="utf-8").strip()
        except OSError:
            return False
        return bool(expected) and secrets.compare_digest(candidate, expected)