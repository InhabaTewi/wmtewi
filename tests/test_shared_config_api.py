import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app


def auth(token: str) -> dict[str, str]: return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(session, monkeypatch):
    def override_session(): yield session
    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    app.dependency_overrides[dependencies.get_session] = override_session
    try: yield TestClient(app)
    finally: app.dependency_overrides.clear()


def login(client: TestClient, name: str, admin: bool = False) -> str:
    return client.post("/auth/dev-login", json={"username": name, "admin": admin}).json()["access_token"]


def test_shared_config_profiles_resolver_and_secret_redaction(client: TestClient) -> None:
    user, admin = login(client, "config-user"), login(client, "config-admin", True)
    assert client.get("/admin/dialogue-lab/shared-config", headers=auth(user)).status_code == 403
    assert client.get("/admin/dialogue-lab/shared-config", headers=auth("service-token")).status_code == 401
    shared = client.patch("/admin/dialogue-lab/shared-config", headers=auth(admin), json={"history_limit": 12, "default_provider": "cloud", "default_model": "base-model", "memory_config": {"mode": "saved"}, "airi_modules": {"enabled": True}})
    assert shared.status_code == 200 and shared.json()["history_limit"] == 12
    copied = client.post("/admin/dialogue-lab/provider-profiles/default/copy", headers=auth(admin), json={"profile_id": "copy", "name": "Copy", "description": "copy test"})
    assert copied.status_code == 201
    assert client.patch("/admin/dialogue-lab/provider-profiles/copy", headers=auth(admin), json={"name": "Copy Updated"}).json()["name"] == "Copy Updated"
    configured = client.patch("/admin/dialogue-lab/provider-profiles/default/providers/cloud", headers=auth(admin), json={"default_model": "provider-model", "api_key_env": "TEST_PROVIDER_KEY", "api_key_secret_ref": "secret/ref"})
    assert configured.status_code == 200 and "secret/ref" not in configured.text
    assert client.patch("/admin/dialogue-lab/provider-profiles/default/providers/cloud", headers=auth(admin), json={"api_key": "not-allowed"}).status_code == 422
    resolved = client.get("/admin/dialogue-lab/runtime-config/resolve", headers=auth(admin))
    assert resolved.status_code == 200 and resolved.json()["provider"]["source"] == "shared_config"
    runtime = client.get("/admin/dialogue-lab/model-runtime", headers=auth(admin))
    assert runtime.status_code == 200 and runtime.json()["active_profile"] == "default"