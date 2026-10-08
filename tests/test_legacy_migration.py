import json
import importlib
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select

from packages.legacy_importer import apply_artifacts, inspect_artifacts
from packages.legacy_migration import graph_artifact, normalize_turn, sanitize
from packages.persistence.models import CharacterCard, MemoryAtomRecord, Message, SessionRecord
from packages.schemas.memory import MemoryImportAtom


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_normalizer_redacts_credentials_keeps_session_ids_and_builds_graph():
    assert sanitize({"session_id": "legacy-1", "token": "omit", "nested": {"password": "omit", "ok": 1}}) == {
        "session_id": "legacy-1", "nested": {"ok": 1}
    }
    messages = normalize_turn("turn-1", {"session_id": "legacy-1", "user_message": "hello", "assistant_message": "tea"})
    atom = MemoryImportAtom(
        id=uuid4(), type="preference", content="Likes tea", scope="legacy", importance=0.8, confidence=0.9,
        confirmed=True, source_runtime_mode="import", created_at=datetime.now(UTC), updated_at=datetime.now(UTC),
    )
    graph, warnings = graph_artifact([atom], messages)
    assert {message["role"] for message in messages} == {"user", "assistant"}
    assert graph["nodes"][0]["kind"] == "Character"
    assert graph["relationships"]
    assert warnings == []


def test_disposable_import_is_idempotent(session, tmp_path: Path):
    created_at = datetime.now(UTC).isoformat()
    memory_id = str(uuid4())
    message_id = str(uuid4())
    _write_json(tmp_path / "cards.json", [{"card_id": "inaba", "name": "Inaba", "metadata": {}, "extensions": {}}])
    _write_jsonl(tmp_path / "memory.jsonl", [{
        "id": memory_id, "type": "stable_fact", "content": "Legacy fact", "scope": "legacy", "importance": 0.5,
        "confidence": 0.5, "confirmed": True, "source_runtime_mode": "import", "created_at": created_at, "updated_at": created_at,
        "subject_id": None, "object_id": None, "persona_id": "inaba", "session_id": None, "source_event_id": None,
        "valid_from": None, "valid_to": None, "version": 1, "supersedes_id": None,
    }])
    _write_jsonl(tmp_path / "sessions.jsonl", [{"id": "legacy:s1", "channel": "legacy", "user_id": "u1", "channel_user_key": "u1", "title": "Legacy"}])
    _write_jsonl(tmp_path / "messages.jsonl", [{"id": message_id, "session_id": "legacy:s1", "role": "user", "content": "hello", "created_at": created_at}])
    _write_jsonl(tmp_path / "traces.jsonl", [])
    _write_json(tmp_path / "profiles.json", [])
    _write_json(tmp_path / "graph_memory.json", {"nodes": [], "relationships": []})

    assert inspect_artifacts(tmp_path).cards == 1
    assert apply_artifacts(session, tmp_path).dry_run
    assert not apply_artifacts(session, tmp_path, dry_run=False).dry_run
    session.commit()
    apply_artifacts(session, tmp_path, dry_run=False)
    session.commit()
    counts = [session.scalar(select(func.count(model.id))) for model in (CharacterCard, MemoryAtomRecord, SessionRecord, Message)]
    assert counts == [1, 1, 1, 1]


def test_exporter_adds_archive_session_for_turn_only_message(tmp_path: Path, monkeypatch):
    source = tmp_path / "legacy" / "data" / "dialogue"
    (source / "memory").mkdir(parents=True)
    _write_json(source / "cards.json", {})
    _write_json(source / "state.json", {})
    _write_json(source / "memory" / "atoms.json", {})
    _write_json(source / "sessions.json", {})
    _write_jsonl(source / "memory" / "dialogue_turns.jsonl", [{
        "turn_id": "turn-only", "session_id": "missing-session", "user_message": "hello", "assistant_message": "world",
    }])
    module = importlib.import_module("scripts.t09_17_legacy_dry_run")
    monkeypatch.setattr(module, "LEGACY_ROOT", tmp_path / "legacy")
    monkeypatch.setattr(module, "OUTPUT_ROOT", tmp_path / "output")
    module.main()
    run = next((tmp_path / "output" / "export" / "t09-17").iterdir())
    sessions = [json.loads(line) for line in (run / "sessions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [item["id"] for item in sessions] == ["legacy:missing-session"]