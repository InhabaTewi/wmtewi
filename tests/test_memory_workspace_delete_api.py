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


def atom(session, content: str = "Delete-safe memory") -> MemoryAtomRecord:
    record = MemoryAtomRecord(type="preference", scope="group", subject_id="delete-user", session_id="delete-session", content=content, importance=0.4, confidence=0.5, confirmed=True, source_runtime_mode="human")
    session.add(record)
    session.commit()
    return record


def delete_schema(client: TestClient, token: str, record_id: str) -> dict:
    response = client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record_id}/delete-schema", headers=auth(token))
    assert response.status_code == 200
    return response.json()


def delete_body(record_hash: str, confirm: str = "DELETE_MEMORY_RECORD") -> dict:
    return {"expected_record_hash": record_hash, "confirm": confirm, "reason": "Incorrectly extracted memory"}


def delete_request(client: TestClient, endpoint: str, token: str, body: dict):
    return client.request("DELETE", endpoint, headers=auth(token), json=body)


def test_memory_workspace_delete_schema_is_atom_only_and_admin_only(client: TestClient, session) -> None:
    record = atom(session)
    user, admin = login(client, "delete-user"), login(client, "delete-admin", True)
    assert client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}/delete-schema", headers=auth(user)).status_code == 403
    assert client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}/delete-schema", headers=auth("service-token")).status_code == 401
    payload = delete_schema(client, admin, str(record.id))
    assert payload["delete_supported"] is True and payload["soft_delete"] is True and payload["destructive"] is True
    assert payload["confirm_phrase"] == "DELETE_MEMORY_RECORD" and len(payload["current_record_hash"]) == 64
    assert payload["safe_record_preview"]["preview"] == "Delete-safe memory"
    assert "content" not in payload["safe_record_preview"] and "service-token" not in str(payload)
    unsupported = client.get(f"/admin/dialogue-lab/memory-workspace/timeline/{record.id}/delete-schema", headers=auth(admin))
    assert unsupported.status_code == 200 and unsupported.json()["delete_supported"] is False and unsupported.json()["reason"]


def test_memory_workspace_atom_delete_requires_confirmation_current_hash_and_soft_deletes(client: TestClient, session) -> None:
    record = atom(session)
    admin = login(client, "delete-success", True)
    current = delete_schema(client, admin, str(record.id))["current_record_hash"]
    endpoint = f"/admin/dialogue-lab/memory-workspace/atom/{record.id}"
    assert delete_request(client, endpoint, admin, {"confirm": "DELETE_MEMORY_RECORD"}).status_code == 422
    assert delete_request(client, endpoint, admin, delete_body(current, "NO")).status_code == 400
    assert delete_request(client, endpoint, admin, delete_body("a" * 64)).status_code == 409
    deleted = delete_request(client, endpoint, admin, delete_body(current))
    assert deleted.status_code == 200 and deleted.json()["soft_delete"] is True and deleted.json()["record"]["active"] is False
    session.expire_all()
    persisted = session.get(MemoryAtomRecord, record.id)
    assert persisted is not None and persisted.valid_to is not None
    workspace = client.get("/admin/dialogue-lab/memory-workspace", headers=auth(admin)).json()
    assert workspace["summary"]["memory_atoms"] == 0 and workspace["atoms"] == []
    revisions = client.get(f"/admin/dialogue-lab/memory-workspace/atom/{record.id}/revisions", headers=auth(admin)).json()
    assert revisions[0]["changed_fields"] == ["valid_to"] and revisions[0]["safe_after_snapshot"]["active"] is False
    audit = client.get(f"/admin/dialogue-lab/memory-workspace/audit?record_id={record.id}&action=delete", headers=auth(admin)).json()
    assert any(event["action"] == "delete" and event["result"] == "success" for event in audit)
    repeated = delete_request(client, endpoint, admin, delete_body(deleted.json()["record_hash"]))
    assert repeated.status_code == 409 and "Incorrectly extracted memory" not in repeated.text


def test_memory_workspace_delete_rejects_unsupported_views_and_does_not_echo_rejected_values(client: TestClient, session) -> None:
    record = atom(session)
    admin = login(client, "delete-validation", True)
    current = delete_schema(client, admin, str(record.id))["current_record_hash"]
    rejected_reason = "Bearer abcdefghijklmnopqrstuvwxyz"
    response = delete_request(client, f"/admin/dialogue-lab/memory-workspace/atom/{record.id}", admin, {**delete_body(current, "WRONG"), "reason": rejected_reason})
    assert response.status_code == 400 and "abcdefghijklmnopqrstuvwxyz" not in response.text
    assert delete_request(client, f"/admin/dialogue-lab/memory-workspace/turn/{uuid4()}", admin, delete_body(current)).status_code == 400


def test_memory_workspace_clear_preview_is_atom_only_and_never_mutates(client: TestClient, session) -> None:
    first, second = atom(session, "Preview alpha"), atom(session, "Preview beta")
    admin = login(client, "clear-preview", True)
    payload = {"view_type": "atom", "scope": "group", "keyword": "Preview", "include_turns": True, "include_training_examples": True}
    preview = client.post("/admin/dialogue-lab/memory-workspace/clear-preview", headers=auth(admin), json=payload)
    assert preview.status_code == 200
    body = preview.json()
    assert body["clear_supported"] is True and body["preview_only"] is True and body["matched_counts"] == {"atoms": 2, "turns": 0, "training_examples": 0}
    assert len(body["sample_records"]) == 2 and body["confirm_phrase"] == "CLEAR_MEMORY_RANGE" and "execution remains disabled" in body["reason"]
    session.expire_all()
    assert session.get(MemoryAtomRecord, first.id).valid_to is None and session.get(MemoryAtomRecord, second.id).valid_to is None
    unsupported = client.post("/admin/dialogue-lab/memory-workspace/clear-preview", headers=auth(admin), json={"view_type": "turn"})
    assert unsupported.status_code == 200 and unsupported.json()["clear_supported"] is False
    assert client.post("/admin/dialogue-lab/memory-workspace/clear-preview", headers=auth(login(client, "clear-user")), json=payload).status_code == 403
    assert client.post("/admin/dialogue-lab/memory-workspace/clear-preview", headers=auth("service-token"), json=payload).status_code == 401