from pathlib import Path
from subprocess import CompletedProcess

import httpx
from fastapi.testclient import TestClient

from apps.qq_broker.main import create_app
from apps.qq_broker.service import BrokerAuthenticator, BrokerSettings, NapCatController


class FakeRunner:
    def __init__(self, running: bool = True):
        self.running = running
        self.commands: list[list[str]] = []

    def run(self, arguments: list[str]) -> CompletedProcess[str]:
        self.commands.append(arguments)
        if "inspect" in arguments:
            return CompletedProcess(arguments, 0, "true" if self.running else "false", "")
        if "start" in arguments:
            self.running = True
        return CompletedProcess(arguments, 0, "", "")


def test_broker_requires_token_and_exposes_only_safe_data(tmp_path: Path) -> None:
    token_file = tmp_path / "broker-token"
    token_file.write_text("test-token\n")
    runner = FakeRunner()
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"data": {"isLogin": False, "coreReady": False, "qrcodeurl": "https://qr.invalid/code", "loginError": "secret failure"}}))
    controller = NapCatController(BrokerSettings(token_file=token_file), runner=runner, client=httpx.Client(transport=transport))
    client = TestClient(create_app(controller, BrokerAuthenticator(token_file)))

    assert client.get("/qq/status").status_code == 401
    assert client.get("/qq/status", headers={"X-Inaba-Broker-Token": "wrong"}).status_code == 401
    status = client.get("/qq/status", headers={"X-Inaba-Broker-Token": "test-token"})
    assert status.status_code == 200
    assert status.json()["login_state"] == "pending"
    assert status.json()["test_send_available"] is False
    assert "secret failure" not in status.text and "https://qr.invalid" not in status.text
    assert all(command[:2] == ["/usr/bin/podman", "inspect"] for command in runner.commands)