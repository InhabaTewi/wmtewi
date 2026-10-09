import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.persistence.models import CharacterCard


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


def card(card_id: str = "card-one") -> dict:
    return {"card_id": card_id, "name": "Card One", "description": "Searchable description", "system_prompt": "PROMPT SECRET", "post_history_instructions": "POST SECRET", "provider_override": "fixture", "model_override": "fixture-model", "extensions": {"unknown": {"keep": True}, "api_key": "do-not-return"}}


def test_card_crud_revisions_bindings_and_redaction(client: TestClient) -> None:
    user, admin = login(client, "card-user"), login(client, "card-admin", True)
    assert client.get("/admin/dialogue-lab/cards", headers=auth(user)).status_code == 403
    assert client.get("/admin/dialogue-lab/cards", headers=auth("service-token")).status_code == 401
    created = client.post("/admin/dialogue-lab/cards", headers=auth(admin), json=card())
    assert created.status_code == 201 and created.json()["system_prompt"]["length"] == len("PROMPT SECRET")
    assert "PROMPT SECRET" not in created.text and "do-not-return" not in created.text
    updated = client.patch("/admin/dialogue-lab/cards/card-one", headers=auth(admin), json={"name": "Card Updated", "personality": "Patient"})
    assert updated.status_code == 200
    detail = client.get("/admin/dialogue-lab/cards/card-one", headers=auth(admin)).json()
    assert len(detail["revisions"]) == 2
    assert client.post("/admin/dialogue-lab/cards/card-one/publish", headers=auth(admin), json={"confirm": False}).status_code == 422
    assert client.post("/admin/dialogue-lab/cards/card-one/publish", headers=auth(admin), json={"confirm": True}).json()["status"] == "published"
    assert client.post("/admin/dialogue-lab/card-bindings/debug-default", headers=auth(admin), json={"card_id": "card-one"}).status_code == 200
    assert client.post("/admin/dialogue-lab/cards", headers=auth(admin), json=card("card-two")).status_code == 201
    assert client.post("/admin/dialogue-lab/card-bindings/debug-default", headers=auth(admin), json={"card_id": "card-two"}).status_code == 200
    cards = {item["card_id"]: item for item in client.get("/admin/dialogue-lab/cards", headers=auth(admin)).json()}
    assert not cards["card-one"]["is_default_debug"] and cards["card-two"]["is_default_debug"]
    group = client.post("/admin/dialogue-lab/card-bindings/group", headers=auth(admin), json={"card_id": "card-one", "group_id": "123456789"})
    assert group.json()["target_id"] == "12***89"
    assert client.request("DELETE", "/admin/dialogue-lab/cards/card-one", headers=auth(admin), json={"confirm": True}).json()["status"] == "archived"
    assert client.post("/admin/dialogue-lab/card-bindings/bot-default", headers=auth(admin), json={"card_id": "card-one"}).status_code == 422


def test_legacy_paired_message_examples_are_readable_to_admins(client: TestClient, session) -> None:
    session.add(CharacterCard(card_id="legacy-pairs", name="Legacy pairs", message_examples=[["{{user}}: hello", "{{char}}: hi"]]))
    session.commit()
    viewer, admin = login(client, "legacy-viewer"), login(client, "legacy-admin", True)
    assert client.get("/admin/dialogue-lab/cards", headers=auth(viewer)).status_code == 403
    response = client.get("/admin/dialogue-lab/cards", headers=auth(admin))
    assert response.status_code == 200
    card_read = next(item for item in response.json() if item["card_id"] == "legacy-pairs")
    assert card_read["message_examples"] == ["{{user}}: hello\n{{char}}: hi"]


def test_ccv3_round_trip_preserves_extensions(client: TestClient) -> None:
    admin = login(client, "ccv3-admin", True)
    base = Path("tests/fixtures/ccv3")
    full = json.loads((base / "full_airi_extensions_card.json").read_text())
    invalid = json.loads((base / "invalid_spec.json").read_text())
    assert client.post("/admin/dialogue-lab/cards/import-ccv3", headers=auth(admin), json={"card": invalid}).status_code == 422
    imported = client.post("/admin/dialogue-lab/cards/import-ccv3", headers=auth(admin), json={"card": full})
    assert imported.status_code == 201 and "unknown_extension" in imported.json()["extensions"]
    exported = client.get(f"/admin/dialogue-lab/cards/{imported.json()['card_id']}/export-ccv3", headers=auth(admin))
    assert exported.status_code == 200
    assert exported.json()["spec"] == "chara_card_v3"
    assert exported.json()["data"]["extensions"]["unknown_extension"] == {"keep": "this"}
    assert exported.json()["data"]["unknown_field"] == {"nested": True}