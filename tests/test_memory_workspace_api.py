from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.persistence.models import BehaviorExample, InteractionTrace, MemoryAtomRecord, Message, PersonaVersion, SessionRecord, TrainingCandidate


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


def test_memory_workspace_is_admin_only_and_has_stable_empty_shape(client: TestClient) -> None:
    user, admin = login(client, "workspace-user"), login(client, "workspace-admin", True)
    assert client.get("/admin/dialogue-lab/memory-workspace", headers=auth(user)).status_code == 403
    assert client.get("/admin/dialogue-lab/memory-workspace", headers=auth("service-token")).status_code == 401
    response = client.get("/admin/dialogue-lab/memory-workspace", headers=auth(admin))
    assert response.status_code == 200
    assert response.json()["summary"] == {"memory_atoms": 0, "timeline_events": 0, "relationship_edges": 0, "raw_turns": 0, "training_examples": 0}
    assert response.json()["capabilities"] == {"edit": False, "delete": False, "clear": False, "export": True}


def test_memory_workspace_filters_and_redacts_seeded_records(client: TestClient, session) -> None:
    admin = login(client, "workspace-seed", True)
    persona = PersonaVersion(persona_id="workspace", version="1", display_name="Workspace", system_prompt="SYSTEM PROMPT SECRET")
    trace = InteractionTrace(id=uuid4(), event_id=uuid4(), payload={"authorization": "hidden"})
    session.add_all([persona, trace])
    session.flush()
    session.add_all([SessionRecord(id="workspace-session", channel="web", user_id="workspace-user", title="Workspace"), MemoryAtomRecord(type="preference", scope="group", subject_id="workspace-user", session_id="workspace-session", content="Atom content " + "x" * 200, importance=0.9, confidence=0.8, confirmed=True, source_runtime_mode="human"), Message(session_id="workspace-session", role="user", content="Turn content " + "y" * 200, trace_id=trace.id), BehaviorExample(persona_version_id=persona.id, input_text="Example input", output_text="Example output"), TrainingCandidate(trace_id=trace.id, approved=False, reason="Candidate review")])
    session.commit()
    response = client.get("/admin/dialogue-lab/memory-workspace?semantic_type=preference&keyword=content", headers=auth(admin))
    assert response.status_code == 200
    payload = response.json()
    assert payload["atoms"][0]["semantic_type"] == "preference" and payload["atoms"][0]["preview"].endswith("...")
    assert payload["turns"][0]["preview"].endswith("...")
    assert {row["kind"] for row in payload["training_examples"]} == {"behavior_example", "training_candidate"}
    assert "SYSTEM PROMPT SECRET" not in response.text and "hidden" not in response.text and "authorization" not in response.text


def test_memory_workspace_paginates_and_whitelists_sort_fields(client: TestClient, session) -> None:
    admin = login(client, "workspace-page", True)
    session.add_all([
        MemoryAtomRecord(type="stable_fact", scope="group", subject_id="workspace-user", session_id="workspace-page", content="Second safe atom", importance=0.5, confidence=0.5, confirmed=True, source_runtime_mode="human"),
        MemoryAtomRecord(type="preference", scope="group", subject_id="workspace-user", session_id="workspace-page", content="First safe atom", importance=0.5, confidence=0.5, confirmed=True, source_runtime_mode="human"),
    ])
    session.commit()

    response = client.get("/admin/dialogue-lab/memory-workspace?view=atoms&page_size=1&page=1&sort_by=semantic_type&sort_order=asc", headers=auth(admin))
    assert response.status_code == 200
    payload = response.json()
    assert payload["pagination"] == {"page": 1, "page_size": 1, "totals": {"atoms": 2, "timeline": 2, "relationships": 0, "turns": 0, "training_examples": 0}}
    assert payload["atoms"][0]["semantic_type"] == "preference"
    assert client.get("/admin/dialogue-lab/memory-workspace?view=atoms&sort_by=drop_table", headers=auth(admin)).status_code == 422