"""Guarded T09-20 legacy artifact importer for the production Core runtime."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.legacy_importer import apply_artifacts, inspect_artifacts
from packages.persistence.config import settings
from packages.persistence.models import CharacterCard, MemoryAtomRecord, Message, SessionRecord
from packages.production_graph_runtime import configure_production_graph_runtime


def _jsonl_ids(path: Path) -> list[str]:
    return [json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines() if line]


def _validate_imported_counts(session: Session, artifact_root: Path, plan: object) -> None:
    cards = [item["card_id"] for item in json.loads((artifact_root / "cards.json").read_text(encoding="utf-8"))]
    memory_ids = _jsonl_ids(artifact_root / "memory.jsonl")
    session_ids = _jsonl_ids(artifact_root / "sessions.jsonl")
    message_ids = _jsonl_ids(artifact_root / "messages.jsonl")
    imported = (
        session.scalar(select(func.count(CharacterCard.id)).where(CharacterCard.card_id.in_(cards))),
        session.scalar(select(func.count(MemoryAtomRecord.id)).where(MemoryAtomRecord.id.in_(memory_ids))),
        session.scalar(select(func.count(SessionRecord.id)).where(SessionRecord.id.in_(session_ids))),
        session.scalar(select(func.count(Message.id)).where(Message.id.in_(message_ids))),
    )
    expected = (plan.cards, plan.memory_atoms, plan.sessions, plan.messages)
    if imported != expected:
        raise RuntimeError(f"Imported stable-ID counts do not match artifact plan: {imported!r} != {expected!r}")


def main() -> None:
    artifact_value = os.environ.get("T09_20_ARTIFACT_ROOT")
    if not artifact_value:
        raise RuntimeError("T09_20_ARTIFACT_ROOT is required")
    artifact_root = Path(artifact_value)
    plan = inspect_artifacts(artifact_root)
    apply = os.environ.get("T09_20_PRODUCTION_IMPORT_AUTHORIZED") == "YES"
    if not apply:
        print(f"dry_run=PASS cards={plan.cards} memory_atoms={plan.memory_atoms} sessions={plan.sessions} messages={plan.messages} graph_nodes={plan.graph_nodes} turns_archive={plan.turns} profiles_archive={plan.state_profiles_archived} traces_archive={plan.traces_archived}")
        return

    graph_store = configure_production_graph_runtime()
    if graph_store is None:
        raise RuntimeError("Production graph runtime is not configured")
    graph_store.ping()
    engine = create_engine(settings.database_url)
    try:
        with Session(engine) as session:
            apply_artifacts(session, artifact_root, graph_store=graph_store, dry_run=False)
            session.commit()
            apply_artifacts(session, artifact_root, graph_store=graph_store, dry_run=False)
            session.commit()
            _validate_imported_counts(session, artifact_root, plan)
        graph = graph_store.summary("inaba-miyume")
        if graph.node_count != plan.graph_nodes:
            raise RuntimeError("Imported graph node count does not match artifact plan")
    finally:
        engine.dispose()
        graph_store.close()
    print(f"apply=PASS cards={plan.cards} memory_atoms={plan.memory_atoms} sessions={plan.sessions} messages={plan.messages} graph_nodes={plan.graph_nodes} turns_archive={plan.turns} profiles_archive={plan.state_profiles_archived} traces_archive={plan.traces_archived} idempotency=PASS")


if __name__ == "__main__":
    main()