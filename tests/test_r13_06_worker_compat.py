"""R13-06 regression tests: worker compatibility + unified entry (T01-T35 subset).

Covers the capabilities list/dict compatibility fix, the dedicated ``enabled``
column, worker read mapping, enable/disable semantics, heartbeat preservation,
claim gating, and admin auth boundaries. Runs against an in-memory SQLite DB via
``Base.metadata.create_all``.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.local_model.service import LocalModelService
from packages.local_model.worker_compat import normalize_capabilities, worker_read
from packages.persistence.models import InferenceJob, ModelVersion, PersonaVersion, User, WorkerNode
from packages.providers.base import ProviderUnavailableError
from packages.providers.router import ProviderRouter
from packages.schemas.inference import InferenceJobStatus
from packages.schemas.worker import (
    WorkerCapability,
    WorkerCapabilityStatus,
    WorkerHeartbeatRequest,
    WorkerRegisterRequest,
    WorkerStatus,
)
from packages.worker_nodes.service import WorkerRegistryService

TIMEOUT = 45
NOW = datetime(2026, 12, 31, 0, 0, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# T01-T07  normalize_capabilities shape tolerance
# --------------------------------------------------------------------------- #
def test_t01_legacy_dict_capabilities():
    assert normalize_capabilities(
        {"enabled": True, "capabilities": ["inference", "train_lora"], "gpu": "RTX 4090"}
    ) == ["inference", "train_lora"]


def test_t02_new_list_capabilities():
    assert normalize_capabilities(["llm.inference", "tts"]) == ["llm.inference", "tts"]


def test_t03_empty_list():
    assert normalize_capabilities([]) == []


def test_t04_empty_dict():
    assert normalize_capabilities({}) == []


def test_t05_none():
    assert normalize_capabilities(None) == []


def test_t06_abnormal_shapes():
    assert normalize_capabilities(123) == []
    assert normalize_capabilities("llm.inference") == ["llm.inference"]
    assert normalize_capabilities(["a", 1, None, "b", ""]) == ["a", "1", "b"]


def test_t07_unknown_dict_fields_are_ignored():
    assert normalize_capabilities({"unknown": "x", "another": [1, 2]}) == []


# --------------------------------------------------------------------------- #
# worker_read mapping (T08, T12-T17, T31)
# --------------------------------------------------------------------------- #
def _node(**overrides) -> WorkerNode:
    values = dict(
        id=uuid4(),
        worker_id="test-worker-01",
        node_name="rtx5090-01",
        status="ONLINE",
        capabilities=["llm.inference"],
        last_heartbeat_at=datetime.now(UTC),
        gpu_name="NVIDIA RTX 5090",
        gpu_count=1,
        vram_total_mb=32768,
        loaded_model="qwen-test",
        service_version="wmtewi.gpu-pool.v1",
        enabled=True,
    )
    values.update(overrides)
    return WorkerNode(**values)


def test_t08_mixed_legacy_and_pool_workers_both_readable(session):
    legacy = WorkerNode(
        worker_id="legacy-01", node_name="legacy-01", status="offline",
        capabilities={"enabled": True, "capabilities": ["inference"], "gpu": "RTX 4090", "vram_gb": 24.0},
    )
    pool = _node()
    session.add_all([legacy, pool])
    session.flush()

    reads = [worker_read(legacy, NOW, TIMEOUT), worker_read(pool, NOW, TIMEOUT)]
    assert len(reads) == 2
    assert reads[0].capabilities == ["inference"]
    assert reads[0].gpu == "RTX 4090"
    assert reads[0].vram_gb == 24.0
    assert reads[1].capabilities == ["llm.inference"]
    assert reads[1].gpu == "NVIDIA RTX 5090"
    assert reads[1].vram_gb == 32.0


def test_t12_offline_worker_without_heartbeat(session):
    node = _node(last_heartbeat_at=None, status="ONLINE")
    read = worker_read(node, NOW, TIMEOUT)
    assert read.status == "offline"


def test_t13_t17_model_state_fields_are_preserved(session):
    node = _node(
        loaded_model="qwen-test",
        capability_statuses={"llm.inference": "available", "tts": "loading"},
        current_task_id="job-123",
    )
    read = worker_read(node, NOW, TIMEOUT)
    assert read.loaded_model == "qwen-test"
    assert read.capability_statuses == {"llm.inference": "available", "tts": "loading"}
    assert read.current_job == "job-123"
    assert read.status == "online"


def test_t31_legacy_dict_fields_preserved(session):
    node = WorkerNode(
        id=uuid4(), worker_id="legacy-02", node_name="legacy-02", status="offline",
        enabled=True,
        capabilities={
            "capabilities": ["inference"],
            "gpu": "RTX 3090", "vram_gb": 24.0, "version": "1.2.3",
            "branch": "main", "commit": "abc1234", "current_job": "job-x",
            "last_error": "oom",
        },
    )
    read = worker_read(node, NOW, TIMEOUT)
    assert read.gpu == "RTX 3090"
    assert read.vram_gb == 24.0
    assert read.version == "1.2.3"
    assert read.branch == "main"
    assert read.commit == "abc1234"
    assert read.current_job == "job-x"
    assert read.last_error == "oom"


# --------------------------------------------------------------------------- #
# LocalModelService (T09-T11, T18-T20)
# --------------------------------------------------------------------------- #
def _admin(session) -> User:
    user = User(
        display_name="Admin", username="admin", auth_type="dev",
        is_active=True, is_admin=True, role="admin",
    )
    session.add(user)
    session.flush()
    return user


def test_t18_empty_model_versions_returns_empty_list(session):
    assert LocalModelService(session).model_versions() == []


def test_model_versions_legacy_row_without_base_model_does_not_500(session):
    session.add(ModelVersion(
        model_id="legacy-model", version="v1", alias=None,
        metadata_={"status": "registered", "candidate": False},
    ))
    session.commit()
    reads = LocalModelService(session).model_versions()
    assert len(reads) == 1
    assert reads[0].name == "legacy-model"
    assert reads[0].base_model == "legacy-model"


def test_model_versions_unauth_is_401(session, monkeypatch):
    def override_session():
        yield session
    monkeypatch.setitem(app.dependency_overrides, dependencies.get_session, override_session)
    response = TestClient(app).get("/admin/local-model/model-versions")
    assert response.status_code == 401


def test_model_versions_non_admin_is_403(session, monkeypatch):
    viewer = User(
        display_name="Viewer", username="viewer", auth_type="dev",
        is_active=True, is_admin=False, role="viewer",
    )
    session.add(viewer)
    session.flush()
    client = _client(session, monkeypatch, user=viewer)
    response = client.get("/admin/local-model/model-versions")
    assert response.status_code == 403


def test_t19_overview_never_500s_when_empty(session):
    overview = LocalModelService(session).overview()
    assert overview.worker_count == 0
    assert overview.online_workers == 0
    assert overview.local_inference_status == "offline"


def test_t20_workers_never_500s_when_empty(session):
    assert LocalModelService(session).workers() == []


def test_t09_heartbeat_preserves_enabled_and_capabilities(session):
    admin = _admin(session)
    registry = WorkerRegistryService(session, heartbeat_timeout_seconds=TIMEOUT)
    registry.register(WorkerRegisterRequest(
        worker_id="pool-01", status=WorkerStatus.ONLINE,
        capabilities=[WorkerCapability.LLM_INFERENCE],
        capability_statuses={WorkerCapability.LLM_INFERENCE: WorkerCapabilityStatus.AVAILABLE},
    ), now=NOW)
    session.flush()

    node = session.scalars(select(WorkerNode).where(WorkerNode.worker_id == "pool-01")).one()
    # Disable the worker, then send a fresh heartbeat.
    LocalModelService(session).set_worker_enabled(node.id, False, admin)
    session.flush()

    registry.heartbeat("pool-01", WorkerHeartbeatRequest(
        status=WorkerStatus.ONLINE,
        capabilities=[WorkerCapability.LLM_INFERENCE],
        capability_statuses={WorkerCapability.LLM_INFERENCE: WorkerCapabilityStatus.RUNNING},
    ), now=NOW + timedelta(seconds=1))

    node = session.query(WorkerNode).filter(WorkerNode.worker_id == "pool-01").one()
    assert node.enabled is False
    assert node.capabilities == ["llm.inference"]
    assert node.capability_statuses == {"llm.inference": "running"}


def test_t10_t11_enable_disable_persist(session):
    admin = _admin(session)
    node = _node()
    session.add(node)
    session.flush()

    service = LocalModelService(session)
    assert service.set_worker_enabled(node.id, False, admin).enabled is False
    assert service.set_worker_enabled(node.id, True, admin).enabled is True


def test_worker_read_maps_all_columns_without_500(session):
    node = _node(
        gpu_name="RTX 5090", vram_total_mb=32768, service_version="v9",
        last_error_category="gpu_unavailable",
    )
    session.add(node)
    session.flush()
    read = LocalModelService(session).workers()[0]
    assert read.gpu == "RTX 5090"
    assert read.vram_gb == 32.0
    assert read.version == "v9"
    assert read.last_error == "gpu_unavailable"


# --------------------------------------------------------------------------- #
# Claim gating (disabled worker cannot claim)
# --------------------------------------------------------------------------- #
def _client(session, monkeypatch, *, admin: User | None = None, user: User | None = None):
    def override_session():
        yield session
    monkeypatch.setitem(app.dependency_overrides, dependencies.get_session, override_session)
    monkeypatch.setitem(app.dependency_overrides, dependencies.require_current_user, lambda: user if user is not None else admin)
    return TestClient(app)


def test_disabled_worker_cannot_claim_inference_job(session, monkeypatch):
    admin = _admin(session)
    node = _node(worker_id="pool-01", node_name="pool-01", enabled=False)
    session.add(node)
    now = datetime.now(UTC)
    job = InferenceJob(
        request_id=uuid4(), trace_id=uuid4(),
        status=InferenceJobStatus.QUEUED.value,
        target_worker_id="pool-01",
        request_payload={"messages": [{"role": "user", "content": "hi"}], "response_schema": {"type": "object"}},
        queued_at=now, expires_at=now + timedelta(seconds=120),
    )
    session.add(job)
    session.commit()

    monkeypatch.setattr("apps.control_api.main._require_bound_worker", lambda *a, **k: None)
    monkeypatch.setattr(dependencies, "is_valid_worker_request", lambda _auth: True)
    client = _client(session, monkeypatch, admin=admin)

    response = client.post("/api/inference/jobs/claim", json={"worker_id": "pool-01"})
    assert response.status_code == 204
    session.refresh(job)
    assert job.status == "QUEUED"
    assert job.claimed_by_worker_id is None


def test_enabled_worker_can_claim_inference_job(session, monkeypatch):
    admin = _admin(session)
    node = _node(worker_id="pool-01", node_name="pool-01", enabled=True)
    session.add(node)
    now = datetime.now(UTC)
    job = InferenceJob(
        request_id=uuid4(), trace_id=uuid4(),
        status=InferenceJobStatus.QUEUED.value,
        target_worker_id="pool-01",
        request_payload={"messages": [{"role": "user", "content": "hi"}], "response_schema": {"type": "object"}},
        queued_at=now, expires_at=now + timedelta(seconds=120),
    )
    session.add(job)
    session.commit()

    monkeypatch.setattr("apps.control_api.main._require_bound_worker", lambda *a, **k: None)
    monkeypatch.setattr(dependencies, "is_valid_worker_request", lambda _auth: True)
    client = _client(session, monkeypatch, admin=admin)

    response = client.post("/api/inference/jobs/claim", json={"worker_id": "pool-01"})
    assert response.status_code == 200
    session.refresh(job)
    assert job.status == "CLAIMED"


# --------------------------------------------------------------------------- #
# Auth boundaries (T21-T23)
# --------------------------------------------------------------------------- #
def test_t21_unauthenticated_overview_is_401(session, monkeypatch):
    def override_session():
        yield session
    monkeypatch.setitem(app.dependency_overrides, dependencies.get_session, override_session)
    response = TestClient(app).get("/admin/local-model/overview")
    assert response.status_code == 401


def test_t22_non_admin_overview_is_403(session, monkeypatch):
    viewer = User(
        display_name="Viewer", username="viewer", auth_type="dev",
        is_active=True, is_admin=False, role="viewer",
    )
    session.add(viewer)
    session.flush()
    client = _client(session, monkeypatch, user=viewer)
    response = client.get("/admin/local-model/overview")
    assert response.status_code == 403


def test_t23_admin_overview_is_200(session, monkeypatch):
    admin = _admin(session)
    client = _client(session, monkeypatch, admin=admin)
    response = client.get("/admin/local-model/overview")
    assert response.status_code == 200
    assert response.json()["worker_count"] == 0


def test_admin_workers_endpoint_returns_empty_without_500(session, monkeypatch):
    admin = _admin(session)
    client = _client(session, monkeypatch, admin=admin)
    response = client.get("/admin/workers")
    assert response.status_code == 200
    assert response.json() == []


def test_admin_workers_exposes_enabled_and_runtime_state(session, monkeypatch):
    admin = _admin(session)
    registry = WorkerRegistryService(session, heartbeat_timeout_seconds=TIMEOUT)
    registry.register(WorkerRegisterRequest(
        worker_id="rtx5090-01", status=WorkerStatus.ONLINE,
        capabilities=[WorkerCapability.LLM_INFERENCE],
        capability_statuses={WorkerCapability.LLM_INFERENCE: WorkerCapabilityStatus.AVAILABLE},
        gpu_name="NVIDIA RTX 5090", gpu_count=1, vram_total_mb=32768,
        vram_used_mb=4096, vram_free_mb=28672, gpu_utilization_percent=12.5,
        gpu_temperature_c=51.0, loaded_model="qwen-test",
        service_version="wmtewi.gpu-pool.v1",
    ), now=datetime.now(UTC))
    session.flush()
    node = session.scalars(select(WorkerNode).where(WorkerNode.worker_id == "rtx5090-01")).one()
    LocalModelService(session).set_worker_enabled(node.id, False, admin)
    session.flush()

    client = _client(session, monkeypatch, admin=admin)
    response = client.get("/admin/workers")
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    row = rows[0]
    assert row["worker_id"] == "rtx5090-01"
    assert row["enabled"] is False
    assert row["gpu_name"] == "NVIDIA RTX 5090"
    assert row["vram_total_mb"] == 32768
    assert row["vram_used_mb"] == 4096
    assert row["loaded_model"] == "qwen-test"
    assert row["capability_statuses"] == {"llm.inference": "available"}
    assert row["effective_status"] == "ONLINE"


# --------------------------------------------------------------------------- #
# Provider routing boundaries (T24-T26)
# --------------------------------------------------------------------------- #
class _FakeProvider:
    def __init__(self, name: str, healthy: bool) -> None:
        self.name = name
        self.model_id = f"{name}-model"
        self.healthy = healthy

    async def health(self) -> bool:
        return self.healthy


@pytest.mark.asyncio
async def test_t24_local_worker_mode_never_falls_back_to_cloud() -> None:
    external = _FakeProvider("cloud", healthy=True)
    local = _FakeProvider("local", healthy=False)

    router = ProviderRouter(external=external, local=local, mode="local_worker")
    with pytest.raises(ProviderUnavailableError):
        await router.select()


@pytest.mark.asyncio
async def test_t25_cloud_mode_without_external_provider_fails_cleanly() -> None:
    router = ProviderRouter(external=None, local=None, mode="cloud")
    with pytest.raises(ProviderUnavailableError):
        await router.select()


@pytest.mark.asyncio
async def test_t26_fallback_mode_requires_both_providers() -> None:
    local = _FakeProvider("local", healthy=True)
    router = ProviderRouter(external=None, local=local, mode="prefer_local_with_cloud_fallback")
    with pytest.raises(ProviderUnavailableError):
        await router.select()


# --------------------------------------------------------------------------- #
# Data preservation + environment isolation (T32-T34)
# --------------------------------------------------------------------------- #
def test_t32_persona_rows_preserved_after_worker_operations(session):
    admin = _admin(session)
    persona = PersonaVersion(
        persona_id="inaba_miyume", version="2.0.0",
        display_name="因幡未梦", system_prompt="你是因幡未梦。", is_active=True,
    )
    session.add(persona)
    session.flush()
    persona_id = persona.id

    node = _node(worker_id="pool-01", node_name="pool-01")
    session.add(node)
    session.flush()
    LocalModelService(session).set_worker_enabled(node.id, False, admin)
    session.commit()

    restored = session.get(PersonaVersion, persona_id)
    assert restored is not None
    assert restored.display_name == "因幡未梦"
    assert restored.is_active is True


def test_t33_legacy_worker_row_without_enabled_defaults_to_true(session):
    node = WorkerNode(
        worker_id="legacy-03", node_name="legacy-03", status="offline",
        capabilities={"enabled": True, "capabilities": ["inference"], "gpu": "RTX 3090"},
    )
    session.add(node)
    session.commit()
    assert node.enabled is True
    read = worker_read(node, NOW, TIMEOUT)
    assert read.enabled is True


def test_t34_enabled_column_exists_and_is_non_nullable():
    column = WorkerNode.__table__.columns["enabled"]
    assert column is not None
    assert column.nullable is False


# --------------------------------------------------------------------------- #
# Full pipeline regression (T35)
# --------------------------------------------------------------------------- #
def test_t35_full_pipeline_register_heartbeat_list_overview(session):
    registry = WorkerRegistryService(session, heartbeat_timeout_seconds=TIMEOUT)
    registry.register(WorkerRegisterRequest(
        worker_id="rtx5090-01", status=WorkerStatus.ONLINE,
        capabilities=[WorkerCapability.LLM_INFERENCE, WorkerCapability.TTS],
        capability_statuses={
            WorkerCapability.LLM_INFERENCE: WorkerCapabilityStatus.AVAILABLE,
            WorkerCapability.TTS: WorkerCapabilityStatus.LOADING,
        },
        gpu_name="NVIDIA RTX 5090", gpu_count=1, vram_total_mb=32768,
        loaded_model="qwen-test", service_version="wmtewi.gpu-pool.v1",
    ), now=datetime.now(UTC))
    session.flush()

    registry.heartbeat("rtx5090-01", WorkerHeartbeatRequest(
        status=WorkerStatus.ONLINE,
        capabilities=[WorkerCapability.LLM_INFERENCE],
        capability_statuses={WorkerCapability.LLM_INFERENCE: WorkerCapabilityStatus.RUNNING},
        gpu_name="NVIDIA RTX 5090", gpu_count=1, vram_total_mb=32768,
        loaded_model="qwen-test", service_version="wmtewi.gpu-pool.v1",
    ), now=datetime.now(UTC))
    session.flush()

    service = LocalModelService(session)
    workers = service.workers()
    assert len(workers) == 1
    assert workers[0].hostname == "rtx5090-01"
    assert workers[0].enabled is True
    assert workers[0].gpu == "NVIDIA RTX 5090"
    assert workers[0].vram_gb == 32.0
    assert workers[0].loaded_model == "qwen-test"
    assert "llm.inference" in workers[0].capabilities

    overview = service.overview()
    assert overview.worker_count == 1
    assert overview.online_workers == 1
    assert overview.local_inference_status == "ready"

    node = session.scalars(select(WorkerNode).where(WorkerNode.worker_id == "rtx5090-01")).one()
    assert node.capability_statuses == {"llm.inference": "running"}
