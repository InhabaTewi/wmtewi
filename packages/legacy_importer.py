"""Import sanitized T09-17 artifacts into an explicitly supplied disposable store."""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.persistence.models import CharacterCard, MemoryAtomRecord, Message, SessionRecord
from packages.schemas.graph_memory import GraphMemoryImportRequest
from packages.schemas.memory import MemoryImportAtom


class GraphArtifactStore(Protocol):
    def import_artifact(self, request: GraphMemoryImportRequest) -> Any: ...


@dataclass(frozen=True)
class ImportSummary:
    cards: int = 0
    memory_atoms: int = 0
    sessions: int = 0
    messages: int = 0
    turns: int = 0
    graph_nodes: int = 0
    graph_relationships: int = 0
    traces_archived: int = 0
    state_profiles_archived: int = 0
    dry_run: bool = True


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _card_values(raw: dict[str, Any]) -> dict[str, Any]:
    fields = {
        "card_id", "name", "nickname", "creator", "version", "description", "personality", "scenario",
        "system_prompt", "post_history_instructions", "greetings", "greetings_group_only", "notes",
        "notes_multilingual", "tags", "message_examples", "extensions",
    }
    values = {field: raw[field] for field in fields if field in raw}
    values["metadata_"] = raw.get("metadata", {})
    values["status"] = "draft"
    return values


def inspect_artifacts(artifact_root: Path) -> ImportSummary:
    graph = _json(artifact_root / "graph_memory.json")
    return ImportSummary(
        cards=len(_json(artifact_root / "cards.json")),
        memory_atoms=len(_jsonl(artifact_root / "memory.jsonl")),
        sessions=len(_jsonl(artifact_root / "sessions.jsonl")),
        messages=len(_jsonl(artifact_root / "messages.jsonl")),
        turns=len(_jsonl(artifact_root / "turns.jsonl")),
        graph_nodes=len(graph["nodes"]),
        graph_relationships=len(graph["relationships"]),
        traces_archived=len(_jsonl(artifact_root / "traces.jsonl")),
        state_profiles_archived=len(_json(artifact_root / "profiles.json")),
        dry_run=True,
    )


def apply_artifacts(
    session: Session,
    artifact_root: Path,
    *,
    graph_store: GraphArtifactStore | None = None,
    dry_run: bool = True,
) -> ImportSummary:
    """Upsert normalized data. Caller owns the transaction and target selection."""
    summary = inspect_artifacts(artifact_root)
    if dry_run:
        return summary

    for raw in _json(artifact_root / "cards.json"):
        card = session.scalar(select(CharacterCard).where(CharacterCard.card_id == raw["card_id"]))
        values = _card_values(raw)
        if card is None:
            session.add(CharacterCard(**values))
        else:
            for field, value in values.items():
                setattr(card, field, value)

    for raw in _jsonl(artifact_root / "memory.jsonl"):
        atom = MemoryImportAtom.model_validate(raw)
        record = session.get(MemoryAtomRecord, atom.id)
        values = atom.model_dump(exclude={"created_at", "updated_at"})
        if record is None:
            session.add(MemoryAtomRecord(**values, created_at=atom.created_at, updated_at=atom.updated_at))
        else:
            for field, value in values.items():
                setattr(record, field, value)

    for raw in _jsonl(artifact_root / "sessions.jsonl"):
        record = session.get(SessionRecord, raw["id"])
        values = {key: raw[key] for key in ("id", "channel", "user_id", "channel_user_key", "title")}
        if record is None:
            session.add(SessionRecord(**values))
        else:
            for field, value in values.items():
                setattr(record, field, value)

    for raw in _jsonl(artifact_root / "messages.jsonl"):
        message_id = UUID(raw["id"])
        record = session.get(Message, message_id)
        values = {"id": message_id, "session_id": raw["session_id"], "role": raw["role"], "content": raw["content"]}
        if record is None:
            session.add(Message(**values, created_at=datetime.fromisoformat(raw["created_at"])))
        else:
            for field, value in values.items():
                setattr(record, field, value)

    if graph_store is not None:
        graph_store.import_artifact(GraphMemoryImportRequest.model_validate(_json(artifact_root / "graph_memory.json")))
    return ImportSummary(**{**summary.__dict__, "dry_run": False})