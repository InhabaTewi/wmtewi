from pathlib import Path

import httpx

from packages.persistence.config import Settings
from packages.qq_login.service import HttpQQLoginBroker


def test_http_broker_projects_status_and_uses_token_file(tmp_path: Path) -> None:
    token_file = tmp_path / "broker-token"
    token_file.write_text("client-test-token\n")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["X-Inaba-Broker-Token"] == "client-test-token"
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/qq/login/qr":
            return httpx.Response(200, content=b"fake-png")
        return httpx.Response(200, json={"state": "login_pending", "runtime_available": True, "login_state": "pending", "qr_available": True, "test_send_available": False, "test_send_state": "not_configured", "outbound_enabled": False, "public_exposure": False, "token": "must-not-leak"})

    settings = Settings(qq_broker_enabled=True, qq_broker_token_file=str(token_file), qq_broker_url="http://broker.invalid")
    broker = HttpQQLoginBroker(settings, httpx.Client(base_url=settings.qq_broker_url, transport=httpx.MockTransport(handler)))

    status = broker.status()
    assert status["broker_state"] == "healthy"
    assert status["test_send_state"] == "not_configured"
    assert "must-not-leak" not in str(status)
    assert broker.prepare()["login_state"] == "pending"
    assert broker.qr_image() == b"fake-png"
    assert all(request.headers["X-Inaba-Broker-Token"] == "client-test-token" for request in requests)


def test_http_broker_health_failure_is_redacted_unavailable(tmp_path: Path) -> None:
    token_file = tmp_path / "broker-token"
    token_file.write_text("client-test-token\n")
    settings = Settings(qq_broker_enabled=True, qq_broker_token_file=str(token_file), qq_broker_url="http://broker.invalid")
    broker = HttpQQLoginBroker(settings, httpx.Client(base_url=settings.qq_broker_url, transport=httpx.MockTransport(lambda _: httpx.Response(503, text="token=must-not-leak"))))

    assert broker.status() == {
        "state": "unavailable",
        "runtime_available": False,
        "login_state": "unavailable",
        "broker_state": "unavailable",
        "test_send_state": "disabled",
        "public_exposure": False,
        "last_error_category": "health_failed",
    }