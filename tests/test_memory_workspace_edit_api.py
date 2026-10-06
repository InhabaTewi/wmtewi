from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.persistence.models import MemoryAtomRecord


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


def atom(session) -> MemoryAtomRecord:
    record = MemoryAtomRecord(type="preference", scope="group", subject_id="edit-user", session_id="edit-session", content="Original safe memory", importance=0.4, confidence=0.5, confirmed=True, source_runtime_mode="human")
    session.add(record)
    session.commit()
    return record


def schema(client: TestClient, token: str, record_id: str) -> dict:
    response = client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record_id}/edit-schema", headers=auth(token))
    assert response.status_code == 200
    return response.json()


def edit_body(record_hash: str, **payload) -> dict:
    return {"expected_record_hash": record_hash, "confirm": "EDIT_MEMORY_RECORD", "reason": "Correct semantic classification", "payload": payload or {"content": "Corrected safe memory"}}


def test_memory_workspace_edit_schema_permissions_and_capabilities(client: TestClient, session) -> None:
    record = atom(session)
    user, admin = login(client, "edit-user"), login(client, "edit-admin", True)
    assert client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}/edit-schema", headers=auth(user)).status_code == 403
    assert client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}/edit-schema", headers=auth("service-token")).status_code == 401
    payload = schema(client, admin, str(record.id))
    assert payload["edit_supported"] is True and payload["destructive"] is False
    assert payload["editable_fields"] == ["semantic_type", "content", "importance", "confidence"]
    assert "content" not in payload["safe_current_payload"] and payload["safe_current_payload"]["preview"] == "Original safe memory"
    unsupported = client.get(f"/admin/dialogue-lab/memory-workspace/timeline/{record.id}/edit-schema", headers=auth(admin))
    assert unsupported.status_code == 200 and unsupported.json()["edit_supported"] is False


def test_memory_workspace_atom_edit_revision_audit_and_concurrency(client: TestClient, session) -> None:
    record = atom(session)
    admin = login(client, "edit-success", True)
    current = schema(client, admin, str(record.id))
    missing_confirm = client.patch(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}", headers=auth(admin), json={"expected_record_hash": current["current_record_hash"], "payload": {"content": "x"}})
    assert missing_confirm.status_code == 422
    wrong_confirm = client.patch(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}", headers=auth(admin), json={**edit_body(current["current_record_hash"]), "confirm": "NO"})
    assert wrong_confirm.status_code == 400
    saved = client.patch(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}", headers=auth(admin), json=edit_body(current["current_record_hash"], semantic_type="stable_fact", content="Corrected safe memory", importance=0.8))
    assert saved.status_code == 200 and saved.json()["record"]["preview"] == "Corrected safe memory"
    stale = client.patch(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}", headers=auth(admin), json=edit_body(current["current_record_hash"]))
    assert stale.status_code == 409
    revisions = client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}/revisions", headers=auth(admin))
    assert revisions.status_code == 200 and revisions.json()[0]["changed_fields"] == ["semantic_type", "content", "importance"]
    assert "Corrected safe memory" in revisions.text and "content" not in revisions.json()[0]["safe_after_snapshot"]
    audit = client.get(f"/admin/dialogue-lab/memory-workspace/audit?record_id={record.id}", headers=auth(admin))
    assert audit.status_code == 200 and {event["action"] for event in audit.json()} == {"edit", "reject"}


def test_memory_workspace_atom_edit_rejects_unknown_invalid_and_secret_input(client: TestClient, session) -> None:
    record = atom(session)
    admin = login(client, "edit-validation", True)
    current = schema(client, admin, str(record.id))["current_record_hash"]
    for payload in [{"semantic_type": "unknown"}, {"content": ""}, {"api_key": "not-a-real-key"}, {"content": "Bearer abcdefghijklmnopqrstuvwxyz"}]:
        response = client.patch(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}", headers=auth(admin), json=edit_body(current, **payload))
        assert response.status_code in {400, 422}
        assert "not-a-real-key" not in response.text and "abcdefghijklmnopqrstuvwxyz" not in response.text
    assert client.patch(f"/admin/dialogue-lab/memory-workspace/turn/{uuid4()}", headers=auth(admin), json=edit_body(current)).status_code == 400