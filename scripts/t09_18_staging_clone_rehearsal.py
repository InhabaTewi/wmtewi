"""Apply T09-17 artifacts to an explicitly configured staging clone and candidate graph store."""

import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.dialogue_debug import DialogueDebugService
from packages.fixed_qa.service import FixedQAService
from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider, Neo4jGraphMemoryRepository
from packages.legacy_importer import apply_artifacts, inspect_artifacts
from packages.persistence.models import CharacterCard, FixedQASet, MemoryAtomRecord, Message, SessionRecord, User
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.fixed_qa import FixedQAImportRequest


class DeterministicProvider:
    name = "t09-18-rehearsal"
    model_id = "t09-18-rehearsal"

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema, trace_id):
        return AgentResponse(speech="Staging graph rehearsal response.")


def artifact_root() -> Path:
    configured = os.environ.get("T09_17_ARTIFACT_ROOT")
    if configured:
        return Path(configured)
    candidates = sorted(Path("/mnt/data/inaba-t09-16e/export/t09-17").glob("*/provenance.json"))
    if not candidates:
        raise RuntimeError("T09-17 artifact root is unavailable")
    return candidates[-1].parent


def graph_repository() -> Neo4jGraphMemoryRepository:
    from neo4j import GraphDatabase

    uri = os.environ.get("T09_18_NEO4J_URI")
    password_file = os.environ.get("T09_18_NEO4J_PASSWORD_FILE")
    if not uri or not password_file:
        raise RuntimeError("staging rehearsal requires explicit candidate Neo4j configuration")
    path = Path(password_file)
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise RuntimeError("candidate Neo4j credential file must be root-only")
    return Neo4jGraphMemoryRepository(GraphDatabase.driver(uri, auth=("neo4j", path.read_text(encoding="utf-8").strip())))


def main() -> None:
    database_url = os.environ.get("T09_18_STAGING_DATABASE_URL", "")
    if not database_url.startswith("postgresql+") or "staging" not in database_url:
        raise RuntimeError("staging rehearsal refuses a non-staging PostgreSQL target")
    root = artifact_root()
    plan = inspect_artifacts(root)
    engine = create_engine(database_url)
    repository = graph_repository()
    try:
        with Session(engine) as session:
            assert apply_artifacts(session, root, dry_run=True).dry_run
            apply_artifacts(session, root, graph_store=repository, dry_run=False)
            session.commit()
            apply_artifacts(session, root, graph_store=repository, dry_run=False)
            session.commit()
            cards = session.scalar(select(func.count(CharacterCard.id)).where(CharacterCard.card_id.in_([item["card_id"] for item in json.loads((root / "cards.json").read_text(encoding="utf-8"))])))
            memory_ids = [item["id"] for item in (json.loads(line) for line in (root / "memory.jsonl").read_text(encoding="utf-8").splitlines() if line)]
            session_ids = [item["id"] for item in (json.loads(line) for line in (root / "sessions.jsonl").read_text(encoding="utf-8").splitlines() if line)]
            message_ids = [item["id"] for item in (json.loads(line) for line in (root / "messages.jsonl").read_text(encoding="utf-8").splitlines() if line)]
            memories = session.scalar(select(func.count(MemoryAtomRecord.id)).where(MemoryAtomRecord.id.in_(memory_ids)))
            sessions = session.scalar(select(func.count(SessionRecord.id)).where(SessionRecord.id.in_(session_ids)))
            messages = session.scalar(select(func.count(Message.id)).where(Message.id.in_(message_ids)))
            if (cards, memories, sessions, messages) != (plan.cards, plan.memory_atoms, plan.sessions, plan.messages):
                raise RuntimeError("staging import counts do not match artifact plan")
            actor = User(display_name="T09-18 rehearsal", username=f"t09-18-{uuid4().hex}", is_active=True, is_admin=True)
            card = session.scalar(select(CharacterCard).where(CharacterCard.card_id == "inaba-miyume"))
            if card is None:
                card = CharacterCard(card_id="inaba-miyume", name="Inaba Miyume")
                session.add(card)
            session.add(actor)
            session.commit()
            service = DialogueDebugService(session, ProviderRouter(external=DeterministicProvider()), None, graph_context_provider=Neo4jGraphContextProvider(repository))
            debug = service.create(actor, "t09-18-staging", "inaba-miyume")
            projected = asyncio.run(service.send(str(debug.id), "legacy", None, None, False, actor))
            if not projected.graph_memory_context or projected.graph_memory_context.get("source_marker") != "graph_memory":
                raise RuntimeError("Dialogue Debug did not project staging graph context")
            if session.scalar(select(FixedQASet).where(FixedQASet.import_version == "t09-18-staging")) is None:
                FixedQAService(session).import_artifact(FixedQAImportRequest.model_validate({
                    "import_version": "t09-18-staging", "source": "qqbot_sanitized", "character_key": "inaba-miyume",
                    "sensitive_fields_excluded": True, "qq_identifiers_excluded": True,
                    "entries": [{"question": "fixed staging", "answer": "fixed", "match_type": "exact"}],
                }))
            fixed = asyncio.run(service.send(str(debug.id), "fixed staging", None, None, True, actor))
            if fixed.response_source != "fixed_qa":
                raise RuntimeError("Fixed QA did not retain precedence")
            graph = repository.summary("inaba-miyume", "legacy")
            if graph.node_count != plan.graph_nodes:
                raise RuntimeError("candidate graph count does not match artifact")
        print(
            f"PostgreSQL staging import: PASS\nCards: {cards}\nMemory atoms: {memories}\nSessions: {sessions}\n"
            f"Messages: {messages}\nTurns archived: {plan.turns}\n"
            f"Traces archived: {plan.traces_archived}\nGraph nodes: {graph.node_count}\n"
            "Dialogue Debug graph context: PASS\nFixed QA priority: PASS\nImporter idempotency: PASS\nProduction changed: NO"
        )
    finally:
        repository.close()
        engine.dispose()


if __name__ == "__main__":
    main()