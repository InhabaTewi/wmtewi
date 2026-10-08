import asyncio
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from neo4j import GraphDatabase
from pydantic import BaseModel

from packages.dialogue_debug import DialogueDebugService
from packages.fixed_qa.service import FixedQAService
from packages.graph_memory.graphiti_mapper import GraphitiToGraphMemoryMapper
from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider, Neo4jGraphMemoryRepository
from packages.graph_memory.service import GraphMemoryValidationError
from packages.persistence.models import CharacterCard, User
from packages.persona.repository import PersonaRepository
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.fixed_qa import FixedQAImportRequest
from packages.schemas.graph_memory import GraphMemoryImportRequest, GraphitiStyleGraphImportDTO
from packages.schemas.persona import PersonaPackage


IMAGE = "localhost/5-community:latest"
CONTAINER_NAME = "inaba-neo4j-disposable-test"


class DeterministicProvider:
    name = "deterministic-integration"
    model_id = "deterministic-integration-model"

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        return AgentResponse(speech="Graph context test reply.")


class UnavailableGraphContextProvider:
    def context(self, character_key: str | None, query: str) -> dict[str, object] | None:
        raise RuntimeError("graph unavailable")


def _available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@pytest.fixture
def disposable_neo4j():
    image_check = subprocess.run(
        ["podman", "image", "exists", IMAGE], check=False, capture_output=True, text=True
    )
    if image_check.returncode != 0:
        pytest.skip("BLOCKED_NEO4J_IMAGE_REQUIRED")

    port = _available_port()
    password = secrets.token_urlsafe(24)
    descriptor, credential_path = tempfile.mkstemp(prefix="inaba-neo4j-test.")
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w") as credential_file:
            credential_file.write(password)
        started = subprocess.run(
            [
                "podman", "run", "--detach", "--rm", "--name", CONTAINER_NAME,
                "--env", f"NEO4J_AUTH=neo4j/{password}",
                "--publish", f"127.0.0.1:{port}:7687", IMAGE,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if started.returncode != 0:
            pytest.fail("Disposable Neo4j container did not start")

        driver = GraphDatabase.driver(
            f"bolt://127.0.0.1:{port}", auth=("neo4j", password), connection_timeout=3
        )
        deadline = time.monotonic() + 30
        while True:
            try:
                driver.verify_connectivity()
                break
            except Exception as exc:
                if time.monotonic() >= deadline:
                    driver.close()
                    pytest.fail(f"Disposable Neo4j did not become ready: {type(exc).__name__}")
                time.sleep(0.2)
        yield Neo4jGraphMemoryRepository(driver)
        driver.close()
    finally:
        removed = subprocess.run(
            ["podman", "rm", "--force", CONTAINER_NAME], check=False, capture_output=True, text=True
        )
        if removed.returncode not in (0, 1):
            pytest.fail("Disposable Neo4j cleanup failed")
        Path(credential_path).unlink(missing_ok=True)


def _request(character_key: str = "inaba-miyume") -> GraphMemoryImportRequest:
    return GraphMemoryImportRequest.model_validate({
        "import_version": "neo4j-integration-v1",
        "source": "qqbot_sanitized",
        "character_key": character_key,
        "sensitive_fields_excluded": True,
        "qq_identifiers_excluded": True,
        "nodes": [
            {"key": character_key, "kind": "Character", "summary": "Enjoys warm tea", "topics": ["tea"]},
            {"key": "tea", "kind": "Topic", "summary": "Warm tea", "topics": ["tea"]},
        ],
        "relationships": [{"source_key": character_key, "target_key": "tea", "relation": "PREFERS"}],
    })


def test_disposable_neo4j_repository_isolated_and_idempotent(disposable_neo4j):
    repository = disposable_neo4j
    first = repository.import_artifact(_request())
    second = repository.import_artifact(_request())
    repository.import_artifact(_request("other"))

    assert first.adapter_status == "neo4j"
    assert second.node_count == 2
    assert second.relationship_count == 1
    assert set(repository.summary("inaba-miyume", "tea").summaries) == {"Enjoys warm tea", "Warm tea"}
    assert repository.summary("other").node_count == 2
    assert repository.summary("inaba-miyume").node_count == 2

    sensitive = _request()
    sensitive.nodes[0].summary = "token 123456"
    with pytest.raises(GraphMemoryValidationError, match="prohibited"):
        repository.import_artifact(sensitive)

    identifier = _request()
    identifier.nodes[0].summary = "qq identity 123456"
    assert repository.import_artifact(identifier).node_count == 2

    credential = _request()
    credential.nodes[0].summary = "password value"
    with pytest.raises(GraphMemoryValidationError, match="prohibited"):
        repository.import_artifact(credential)


def test_dialogue_debug_projects_injected_neo4j_context_and_keeps_fixed_qa_first(
    session, disposable_neo4j
):
    artifact_path = Path(__file__).parent / "fixtures" / "inaba_miyume_graphiti_sanitized_sample.json"
    artifact = GraphitiStyleGraphImportDTO.model_validate(json.loads(artifact_path.read_text()))
    repository = disposable_neo4j
    repository.import_artifact(GraphitiToGraphMemoryMapper().map(artifact))

    actor = User(display_name="Integration admin", username="neo4j-debug", is_active=True, is_admin=True)
    card = CharacterCard(card_id="inaba-miyume", name="Inaba Miyume")
    session.add_all([actor, card])
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="neo4j-integration", display_name="Inaba", system_prompt="Test")
    )
    session.commit()
    service = DialogueDebugService(
        session,
        ProviderRouter(external=DeterministicProvider()),
        None,
        graph_context_provider=Neo4jGraphContextProvider(repository),
    )
    debug = service.create(actor, "dialogue-debug", "inaba-miyume")

    projected = asyncio.run(service.send(str(debug.id), "tea", None, None, False, actor))

    assert projected.response_source == "provider"
    assert projected.graph_memory_context is not None
    assert projected.graph_memory_context["source_marker"] == "graph_memory"
    assert "redacted_metadata" not in str(projected.graph_memory_context)
    assert "NEO4J_AUTH" not in str(projected.graph_memory_context)

    FixedQAService(session).import_artifact(FixedQAImportRequest.model_validate({
        "import_version": "neo4j-fixed-qa-v1",
        "source": "qqbot_sanitized",
        "character_key": "inaba-miyume",
        "sensitive_fields_excluded": True,
        "qq_identifiers_excluded": True,
        "entries": [{"question": "fixed", "answer": "Fixed response", "match_type": "exact"}],
    }))
    fixed = asyncio.run(service.send(str(debug.id), "fixed", None, None, True, actor))
    assert fixed.response_source == "fixed_qa"
    assert fixed.graph_memory_context is None


def test_dialogue_debug_continues_when_graph_provider_is_unavailable(session):
    actor = User(display_name="Fallback admin", username="graph-fallback", is_active=True, is_admin=True)
    card = CharacterCard(card_id="inaba-miyume", name="Inaba Miyume")
    session.add_all([actor, card])
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="graph-fallback", display_name="Inaba", system_prompt="Test")
    )
    session.commit()
    service = DialogueDebugService(
        session,
        ProviderRouter(external=DeterministicProvider()),
        None,
        graph_context_provider=UnavailableGraphContextProvider(),
    )
    debug = service.create(actor, "dialogue-debug", "inaba-miyume")

    result = asyncio.run(service.send(str(debug.id), "tea", None, None, False, actor))

    assert result.response_source == "provider"
    assert result.graph_memory_context is None