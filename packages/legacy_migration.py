"""Sanitize and normalize legacy Inaba data for isolated migration rehearsals."""

import hashlib
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from packages.schemas.memory import MemoryImportAtom


MIGRATION_NAMESPACE = uuid.UUID("c5ac6756-525d-42a4-90d7-9262bfe3f9c3")
SENSITIVE_KEY = re.compile(r"password|token|cookie|authorization|private.?key|provider.?key", re.IGNORECASE)
CONNECTION_VALUE = re.compile(r"[a-z][a-z0-9+.-]*://[^\s]+", re.IGNORECASE)
SENSITIVE_TEXT = re.compile(r"\b(?:password|token|cookie|authorization|private[ _-]?key|provider[ _-]?key)\b", re.IGNORECASE)
MEMORY_TYPES = {"preference", "stable_fact", "relationship", "promise", "state_change", "plot_point", "episodic_summary"}
ROLE_MAP = {"human": "user", "user": "user", "assistant": "assistant", "bot": "assistant", "system": "system"}


def stable_id(kind: str, legacy_id: str) -> str:
    return str(uuid.uuid5(MIGRATION_NAMESPACE, f"{kind}:{legacy_id}"))


def contains_sensitive_text(value: str) -> bool:
    return bool(SENSITIVE_TEXT.search(value) or CONNECTION_VALUE.search(value))


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): sanitize(item) for key, item in value.items() if not SENSITIVE_KEY.search(str(key))}
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, str) and CONNECTION_VALUE.search(value):
        return "<REDACTED_CONNECTION>"
    return value


def normalize_state(scope: str, raw: Any) -> dict[str, Any]:
    return {"scope": str(scope), "runtime_seed": sanitize(raw) if isinstance(raw, (dict, list, str, int, float, bool)) else {}, "source": "legacy_state"}


def normalize_session(legacy_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    source = sanitize(raw)
    session_id = str(source.get("session_id") or legacy_id)
    scope = str(source.get("scope") or "legacy:inaba")
    return {
        "id": f"legacy:{session_id}"[:256],
        "legacy_id": session_id,
        "channel": "legacy",
        "user_id": str(source.get("user_id") or source.get("group_id") or scope)[:256],
        "channel_user_key": str(source.get("user_id") or source.get("group_id") or scope)[:256],
        "scope": scope,
        "card_id": str(source.get("card_id") or "inaba"),
        "title": str(source.get("title") or f"Legacy session {session_id}")[:256],
        "created_at": _datetime(source.get("created_at")).isoformat(),
        "updated_at": _datetime(source.get("updated_at") or source.get("created_at")).isoformat(),
    }


def normalize_message(session_id: str, legacy_id: str, role: str, content: Any, timestamp: Any) -> dict[str, Any] | None:
    normalized_content = str(content or "").strip()
    if not normalized_content:
        return None
    if contains_sensitive_text(normalized_content):
        return None
    return {
        "id": stable_id("message", f"{session_id}:{legacy_id}:{role}"),
        "session_id": f"legacy:{session_id}"[:256],
        "role": ROLE_MAP.get(role.lower(), "user"),
        "content": normalized_content,
        "created_at": _datetime(timestamp).isoformat(),
    }


def normalize_turn(legacy_id: str, raw: dict[str, Any]) -> list[dict[str, Any]]:
    source = sanitize(raw)
    session_id = str(source.get("session_id") or "unassigned")
    timestamp = source.get("created_at") or source.get("timestamp")
    messages = [
        normalize_message(session_id, legacy_id, "user", source.get("user_message"), timestamp),
        normalize_message(session_id, legacy_id, "assistant", source.get("assistant_message"), timestamp),
    ]
    return [message for message in messages if message is not None]


def normalize_trace(kind: str, legacy_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    source = sanitize(raw)
    timestamp = _datetime(source.get("timestamp") or source.get("created_at")).isoformat()
    return {
        "archive_id": stable_id("trace", f"{kind}:{legacy_id}"),
        "kind": kind,
        "legacy_id": str(source.get("trace_id") or legacy_id),
        "session_id": str(source.get("session_id") or "")[:256],
        "turn_id": str(source.get("turn_id") or "")[:256],
        "timestamp": timestamp,
        "payload": source,
    }


def graph_artifact(memory_atoms: list[MemoryImportAtom], messages: list[dict[str, Any]], character_key: str = "inaba-miyume") -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    nodes = [{"key": character_key, "kind": "Character", "summary": "Legacy Inaba graph memory", "topics": ["legacy"]}]
    relationships = []
    candidates = sorted(memory_atoms, key=lambda atom: (-atom.importance, str(atom.id))) + [
        atom for atom in ()
    ]
    for atom in candidates:
        if len(nodes) >= 128:
            warnings.append("graph_node_limit_reached")
            break
        if contains_sensitive_text(atom.content):
            warnings.append("graph_memory_sensitive_content_skipped")
            continue
        key = f"memory-{str(atom.id).replace('-', '')[:24]}"
        nodes.append({"key": key, "kind": "Memory", "summary": atom.content[:512], "topics": [atom.type, "legacy"]})
        relationships.append({"source_key": character_key, "target_key": key, "relation": "HAS_MEMORY"})
    for message in messages:
        if len(nodes) >= 128:
            break
        key = f"message-{message['id'].replace('-', '')[:23]}"
        nodes.append({"key": key, "kind": "Event", "summary": message["content"][:512], "topics": [message["role"], "legacy"]})
        relationships.append({"source_key": character_key, "target_key": key, "relation": "PARTICIPATED_IN"})
    return {
        "import_version": "t09-17-legacy-v1",
        "source": "qqbot_sanitized",
        "character_key": character_key,
        "nodes": nodes,
        "relationships": relationships,
        "sensitive_fields_excluded": True,
        "qq_identifiers_excluded": True,
    }, warnings


def normalize_card(card_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    card = sanitize(raw)
    return {
        "card_id": str(card.get("card_id") or card_id),
        "name": str(card.get("name") or card_id),
        "nickname": card.get("nickname"),
        "creator": card.get("creator"),
        "version": str(card.get("version") or "legacy"),
        "description": str(card.get("description") or ""),
        "personality": str(card.get("personality") or ""),
        "scenario": str(card.get("scenario") or ""),
        "system_prompt": str(card.get("system_prompt") or ""),
        "post_history_instructions": str(card.get("post_history_instructions") or ""),
        "greetings": list(card.get("greetings") or []),
        "greetings_group_only": list(card.get("greetings_group_only") or []),
        "notes": str(card.get("notes") or ""),
        "notes_multilingual": dict(card.get("notes_multilingual") or {}),
        "tags": list(card.get("tags") or []),
        "message_examples": list(card.get("message_examples") or []),
        "metadata": dict(card.get("metadata") or {}),
        "extensions": dict(card.get("extensions") or {}),
    }


def _datetime(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def normalize_memory(legacy_id: str, raw: dict[str, Any]) -> MemoryImportAtom:
    source = sanitize(raw)
    semantic_type = str(source.get("semantic_type") or source.get("type") or "stable_fact")
    memory_type = semantic_type if semantic_type in MEMORY_TYPES else "stable_fact"
    content = str(source.get("content") or source.get("summary") or "").strip()
    if not content:
        raise ValueError("Legacy memory has no content")
    scope = str(source.get("scope") or "legacy:inaba").strip() or "legacy:inaba"
    created_at = _datetime(source.get("created_at"))
    updated_at = _datetime(source.get("updated_at") or source.get("created_at"))
    return MemoryImportAtom(
        id=uuid.uuid5(MIGRATION_NAMESPACE, f"memory:{legacy_id}"),
        type=memory_type,
        subject_id=str(source["user_id"]) if source.get("user_id") is not None else None,
        object_id=str(source["group_id"]) if source.get("group_id") is not None else None,
        persona_id="inaba",
        session_id=str(source["session_id"]) if source.get("session_id") is not None else None,
        content=content,
        scope=scope,
        importance=min(1.0, max(0.0, float(source.get("importance", 0.5)))),
        confidence=min(1.0, max(0.0, float(source.get("confidence", 0.5)))),
        confirmed=str(source.get("status") or "").lower() in {"confirmed", "active"},
        source_event_id=None,
        source_runtime_mode="import",
        valid_from=_datetime(source["valid_from"]) if source.get("valid_from") else None,
        valid_to=_datetime(source["valid_until"]) if source.get("valid_until") else None,
        version=max(1, int(source.get("version", 1) or 1)),
        supersedes_id=None,
        created_at=created_at,
        updated_at=updated_at,
    )