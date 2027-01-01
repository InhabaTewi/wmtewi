"""Health readiness capability split: 8 dimensions, LOCAL_ONLY not blocked by absent external."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.control_api import dependencies as deps

CAPABILITIES = {
    "database",
    "persona",
    "local_llm",
    "external_llm",
    "embedding",
    "worker_pool",
    "tts",
    "graph_memory",
}


def _async(value):
    async def _inner():
        return value

    return _inner


def _patch_checks(monkeypatch, *, database=True, persona=True, external="not_configured",
                  local="healthy", embedding="not_configured", worker_pool="healthy",
                  tts="healthy", graph="not_configured"):
    monkeypatch.setattr(deps, "check_database_readiness", lambda: database)
    monkeypatch.setattr(deps, "check_persona_readiness", lambda: persona)
    monkeypatch.setattr(deps, "check_external_llm_readiness", _async(external))
    monkeypatch.setattr(deps, "check_local_llm_readiness", _async(local))
    monkeypatch.setattr(deps, "check_embedding_readiness", _async(embedding))
    monkeypatch.setattr(deps, "check_worker_pool_readiness", lambda: worker_pool)
    monkeypatch.setattr(deps, "check_tts_readiness", _async(tts))
    monkeypatch.setattr(deps, "check_graph_memory_readiness", lambda: graph)


@pytest.mark.asyncio
async def test_capability_report_has_only_eight_capabilities(monkeypatch):
    _patch_checks(monkeypatch)
    report = await deps.capability_report()
    assert set(report) == CAPABILITIES


@pytest.mark.asyncio
async def test_readiness_report_includes_status_and_capabilities(monkeypatch):
    _patch_checks(monkeypatch)
    report = await deps.readiness_report()
    assert set(report) == CAPABILITIES | {"status"}


@pytest.mark.asyncio
async def test_local_only_ready_when_external_not_configured(monkeypatch):
    # LOCAL_ONLY: local healthy, external absent -> ready (must NOT be degraded).
    _patch_checks(monkeypatch, external="not_configured", local="healthy")
    report = await deps.readiness_report()
    assert report["status"] == "ready"
    assert report["local_llm"] == "ok"
    assert report["external_llm"] == "not_configured"


@pytest.mark.asyncio
async def test_not_ready_when_no_llm_source_available(monkeypatch):
    _patch_checks(monkeypatch, external="not_configured", local="unavailable")
    report = await deps.readiness_report()
    assert report["status"] == "not_ready"


@pytest.mark.asyncio
async def test_not_ready_when_core_dependency_down(monkeypatch):
    _patch_checks(monkeypatch, persona=False, local="healthy")
    report = await deps.readiness_report()
    assert report["status"] == "not_ready"


@pytest.mark.asyncio
async def test_degraded_when_local_impaired(monkeypatch):
    _patch_checks(monkeypatch, local="degraded", external="not_configured")
    report = await deps.readiness_report()
    assert report["status"] == "degraded"


@pytest.mark.asyncio
async def test_degraded_when_configured_auxiliary_unavailable(monkeypatch):
    # TTS configured but down -> degraded (auxiliary, not hard-blocking).
    _patch_checks(monkeypatch, local="healthy", external="not_configured", tts="unavailable")
    report = await deps.readiness_report()
    assert report["status"] == "degraded"
    assert report["tts"] == "unavailable"


@pytest.mark.asyncio
async def test_external_llm_not_configured_when_base_url_missing(monkeypatch):
    monkeypatch.setattr(deps.settings, "llm_base_url", None)
    assert await deps.check_external_llm_readiness() == "not_configured"


@pytest.mark.asyncio
async def test_embedding_not_configured_when_base_url_missing(monkeypatch):
    monkeypatch.setattr(deps.settings, "embedding_base_url", None)
    monkeypatch.setattr(deps.settings, "embedding_unix_socket", None)
    assert await deps.check_embedding_readiness() == "not_configured"


@pytest.mark.asyncio
async def test_embedding_readiness_uses_unix_socket_when_base_url_missing(monkeypatch):
    monkeypatch.setattr(deps.settings, "embedding_base_url", None)
    monkeypatch.setattr(deps.settings, "embedding_unix_socket", Path("/run/gte.sock"))

    class FakeProvider:
        closed = False

        async def health_status(self):
            return SimpleNamespace(state="healthy")

        async def aclose(self):
            self.closed = True

    class FakeSession:
        closed = False

        def close(self):
            self.closed = True

    provider = FakeProvider()
    session = FakeSession()
    knowledge = SimpleNamespace(session=session, embedding_provider=provider)
    monkeypatch.setattr(deps, "create_knowledge_service", lambda _: knowledge)

    assert await deps.check_embedding_readiness() == "healthy"
    assert session.closed
    assert provider.closed


def test_graph_memory_not_configured_when_backend_not_neo4j(monkeypatch):
    monkeypatch.setattr(deps.settings, "graph_memory_backend", "in_memory")
    assert deps.check_graph_memory_readiness() == "not_configured"


@pytest.mark.asyncio
async def test_local_llm_not_configured_when_no_pool_worker(monkeypatch):
    monkeypatch.setattr(deps.settings, "web_pool_worker_id", None)
    assert await deps.check_local_llm_readiness() == "not_configured"
