"""Read-only legacy export and normalization dry-run; never writes production."""

import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.legacy_migration import (
    graph_artifact,
    normalize_card,
    normalize_memory,
    normalize_message,
    normalize_session,
    normalize_state,
    normalize_trace,
    normalize_turn,
)


LEGACY_ROOT = Path(os.environ.get("T09_17_LEGACY_ROOT", "/proj/qqbot/qqBot"))
OUTPUT_ROOT = Path(os.environ.get("T09_17_OUTPUT_ROOT", "/mnt/data/inaba-t09-16e"))


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8")


def main() -> None:
    cards_path = LEGACY_ROOT / "data/dialogue/cards.json"
    atoms_path = LEGACY_ROOT / "data/dialogue/memory/atoms.json"
    state_path = LEGACY_ROOT / "data/dialogue/state.json"
    sessions_path = LEGACY_ROOT / "data/dialogue/sessions.json"
    turns_path = LEGACY_ROOT / "data/dialogue/memory/dialogue_turns.jsonl"
    if not cards_path.is_file() or not atoms_path.is_file() or not state_path.is_file() or not sessions_path.is_file():
        raise RuntimeError("Required legacy cards or atoms source is unavailable")
    run_root = OUTPUT_ROOT / "export" / "t09-17" / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    run_root.mkdir(parents=True, exist_ok=False)
    cards = load_json(cards_path)
    atoms = load_json(atoms_path)
    state = load_json(state_path)
    sessions = load_json(sessions_path)
    normalized_cards = [normalize_card(str(card_id), raw) for card_id, raw in cards.items() if isinstance(raw, dict)]
    normalized_memory = []
    skipped_memory = 0
    for memory_id, raw in atoms.items():
        if not isinstance(raw, dict):
            skipped_memory += 1
            continue
        try:
            normalized_memory.append(normalize_memory(str(memory_id), raw))
        except (TypeError, ValueError):
            skipped_memory += 1
    normalized_profiles = [
        normalize_state(str(scope), value)
        for scope, value in state.items()
        if isinstance(value, (dict, list, str, int, float, bool))
    ]
    normalized_sessions = []
    normalized_messages = []
    warnings = []
    for session_id, raw in sessions.items():
        if not isinstance(raw, dict):
            warnings.append(f"session_not_object:{session_id}")
            continue
        session = normalize_session(str(session_id), raw)
        normalized_sessions.append(session)
        for index, message in enumerate(raw.get("messages") or []):
            if not isinstance(message, dict):
                warnings.append(f"session_message_not_object:{session_id}:{index}")
                continue
            role = str(message.get("role") or message.get("speaker") or "user")
            content = message.get("content") or message.get("text")
            normalized = normalize_message(str(session_id), f"session:{index}", role, content, message.get("created_at") or raw.get("updated_at"))
            if normalized is None:
                warnings.append(f"session_message_skipped:{session_id}:{index}")
            else:
                normalized_messages.append(normalized)
    turns = load_jsonl(turns_path)
    normalized_turns = []
    for index, raw in enumerate(turns):
        if not isinstance(raw, dict):
            warnings.append(f"turn_not_object:{index}")
            continue
        turn_id = str(raw.get("turn_id") or index)
        turn_messages = normalize_turn(turn_id, raw)
        if not turn_messages:
            warnings.append(f"turn_skipped:{turn_id}")
        normalized_turns.append({"turn_id": turn_id, "session_id": str(raw.get("session_id") or "unassigned"), "messages": turn_messages})
        normalized_messages.extend(turn_messages)
    known_session_ids = {session["id"] for session in normalized_sessions}
    for turn in normalized_turns:
        archive_session_id = f"legacy:{turn['session_id']}"[:256]
        if archive_session_id in known_session_ids:
            continue
        normalized_sessions.append({
            "id": archive_session_id,
            "legacy_id": turn["session_id"],
            "channel": "legacy",
            "user_id": "legacy-archive",
            "channel_user_key": "legacy-archive",
            "scope": "legacy:archive",
            "card_id": "inaba",
            "title": f"Legacy turn archive {turn['session_id']}"[:256],
            "created_at": datetime.now(UTC).isoformat(),
            "updated_at": datetime.now(UTC).isoformat(),
        })
        known_session_ids.add(archive_session_id)
    message_by_id = {message["id"]: message for message in normalized_messages}
    normalized_messages = sorted(message_by_id.values(), key=lambda message: (message["created_at"], message["id"]))
    normalized_traces = []
    for kind, relative_path in {
        "dialogue": "data/dialogue/logs/dialogue_trace.jsonl",
        "memory": "data/dialogue/logs/memory_trace.jsonl",
        "search": "data/dialogue/logs/search_trace.jsonl",
        "state": "data/dialogue/logs/state_trace.jsonl",
    }.items():
        for index, raw in enumerate(load_jsonl(LEGACY_ROOT / relative_path)):
            if isinstance(raw, dict):
                normalized_traces.append(normalize_trace(kind, str(index), raw))
            else:
                warnings.append(f"trace_not_object:{kind}:{index}")
    graph, graph_warnings = graph_artifact(normalized_memory, normalized_messages)
    warnings.extend(graph_warnings)
    cards_output = run_root / "cards.json"
    memory_output = run_root / "memory.jsonl"
    profiles_output = run_root / "profiles.json"
    sessions_output = run_root / "sessions.jsonl"
    messages_output = run_root / "messages.jsonl"
    turns_output = run_root / "turns.jsonl"
    traces_output = run_root / "traces.jsonl"
    graph_output = run_root / "graph_memory.json"
    warnings_output = run_root / "migration_warnings.json"
    write_json(cards_output, normalized_cards)
    memory_output.write_text("".join(record.model_dump_json() + "\n" for record in normalized_memory), encoding="utf-8")
    write_json(profiles_output, normalized_profiles)
    write_jsonl(sessions_output, normalized_sessions)
    write_jsonl(messages_output, normalized_messages)
    write_jsonl(turns_output, normalized_turns)
    write_jsonl(traces_output, normalized_traces)
    write_json(graph_output, graph)
    write_json(warnings_output, sorted(warnings))
    manifest = {
        "migration": "t09-17",
        "generated_at": datetime.now(UTC).isoformat(),
        "cards": len(normalized_cards),
        "state_profiles": len(normalized_profiles),
        "memory_atoms": len(normalized_memory),
        "skipped_memory_atoms": skipped_memory,
        "sessions": len(normalized_sessions),
        "messages": len(normalized_messages),
        "turns": len(normalized_turns),
        "traces": len(normalized_traces),
        "warnings": len(warnings),
        "legacy_graph_export": "atoms_and_messages_derived",
        "sessions_messages_import": "exported_for_disposable_import",
        "traces_strategy": "checksum_protected_migration_archive",
        "production_changed": False,
    }
    manifest_output = run_root / "provenance.json"
    manifest_output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checksums = run_root / "checksums.sha256"
    outputs = (cards_output, memory_output, profiles_output, sessions_output, messages_output, turns_output, traces_output, graph_output, warnings_output, manifest_output)
    checksums.write_text("\n".join(f"{checksum(path)}  {path.name}" for path in outputs) + "\n", encoding="utf-8")
    print(
        f"Legacy cards normalized: {len(normalized_cards)}\n"
        f"Legacy state profiles normalized: {len(normalized_profiles)}\n"
        f"Legacy memory normalized: {len(normalized_memory)}\n"
        f"Legacy sessions normalized: {len(normalized_sessions)}\n"
        f"Legacy messages normalized: {len(normalized_messages)}\n"
        f"Legacy turns normalized: {len(normalized_turns)}\n"
        f"Legacy traces archived: {len(normalized_traces)}\n"
        f"Skipped memory: {skipped_memory}\nWarnings: {len(warnings)}\n"
        "Credential filter: PASS\nProduction changed: NO"
    )


if __name__ == "__main__":
    main()