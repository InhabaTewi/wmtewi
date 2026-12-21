"""Offline capability-sync / race tests (T09-25D-3B-R5).

These tests prove that the inference heartbeat and the training executor now
read the **same unified shared capability state**, eliminating the
last-writer-wins race where the inference heartbeat overwrote the training
capability declared by the training executor.

Every test is offline: no real network, no production register/claim/training.
A small in-memory ``LastWriterWinsRegistry`` simulates the cloud Worker
Registry's last-writer-wins semantics, and ``httpx.MockTransport`` isolates all
HTTP from the network.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from apps.local_model_worker.config import WorkerConfig
from apps.local_model_worker.runtime import LocalWorkerRuntime
from apps.local_model_worker.training_client import TrainingWorkerCloudClient
from apps.local_model_worker.training_config import TrainingConfig
from apps.local_model_worker.training_worker import TrainingWorker
from apps.local_model_worker.worker_capabilities import (
    CapabilityStateError,
    disable_training_capability,
    enable_training_capability,
    normalize_capabilities,
    resolve_capabilities,
    write_capabilities,
)
from packages.schemas.training import TrainingJobClaim
from packages.schemas.worker import WorkerHeartbeatRequest, WorkerStatus

WORKER = "windows-rtx5090-01"
BASE = "https://cloud.example/tewi"


# ------------------------------------------------------------------ fixtures


class DummyInference:
    """Stand-in for the local inference client; ``_metadata`` never touches it."""


def make_config(tmp_path: Path) -> WorkerConfig:
    return WorkerConfig.model_validate(
        {
            "worker_id": WORKER,
            "cloud_base_url": BASE,
            "worker_token_file": str(tmp_path / "token.txt"),
            "artifact_root": str(tmp_path / "artifacts"),
            "log_root": str(tmp_path / "logs"),
        }
    )


def make_runtime(tmp_path: Path, capabilities_path: Path) -> LocalWorkerRuntime:
    return LocalWorkerRuntime(
        make_config(tmp_path),
        None,
        DummyInference(),
        repo_root=tmp_path,
        capabilities_path=capabilities_path,
    )


def metadata_capabilities(runtime: LocalWorkerRuntime) -> list[str]:
    state = {"gpu": None, "local_inference": {"status": "online"}}
    return [cap.value for cap in runtime._metadata(state, WorkerStatus.ONLINE)["capabilities"]]


class LastWriterWinsRegistry:
    """Simulates the cloud Worker Registry's last-writer-wins semantics."""

    def __init__(self) -> None:
        self.workers: dict[str, dict] = {}

    def apply(self, worker_id: str, capabilities: list[str], status: str = "ONLINE") -> None:
        self.workers[worker_id] = {"capabilities": list(capabilities), "status": status}

    def capabilities(self, worker_id: str) -> list[str]:
        return list(self.workers[worker_id]["capabilities"])

    def status(self, worker_id: str) -> str:
        return self.workers[worker_id]["status"]


def register_response(worker_token: str = "per-worker-token") -> dict:
    return {
        "worker": {
            "id": "00000000-0000-0000-0000-0000000000bb",
            "worker_id": WORKER,
            "status": "TRAINING",
            "effective_status": "TRAINING",
            "capabilities": ["llm.inference", "model.training.qlora"],
            "gpu_name": None,
            "gpu_count": None,
            "vram_total_mb": None,
            "vram_used_mb": None,
            "vram_free_mb": None,
            "loaded_model": None,
            "model_version": None,
            "model_alias": None,
            "last_heartbeat_at": None,
            "last_seen_at": None,
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        },
        "worker_token": worker_token,
        "heartbeat_interval_seconds": 10,
        "server_time": "2026-01-01T00:00:00+00:00",
    }


def training_client(registry: LastWriterWinsRegistry | None = None) -> TrainingWorkerCloudClient:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        if registry is not None:
            registry.apply(WORKER, body.get("capabilities", []), status=body.get("status", "TRAINING"))
        return httpx.Response(200, json=register_response())

    return TrainingWorkerCloudClient.from_values(
        worker_id=WORKER,
        cloud_base_url=BASE,
        token="secret-token",
        transport=httpx.MockTransport(handler),
    )


# ------------------------------------------------------- capability semantics


def test_default_heartbeat_declares_only_inference(tmp_path: Path) -> None:
    runtime = make_runtime(tmp_path, tmp_path / "caps.state.json")  # file absent
    assert metadata_capabilities(runtime) == ["llm.inference"]


def test_training_registration_without_window_is_refused(tmp_path: Path) -> None:
    # No state file => the shared state is inference-only, so a training
    # registration must refuse (no model.training.qlora to declare).
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=register_response())

    client = TrainingWorkerCloudClient.from_values(
        worker_id=WORKER, cloud_base_url=BASE, token="t", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(CapabilityStateError):
        asyncio.run(client.register_training_worker(worker_id=WORKER, capabilities_path=tmp_path / "missing.json"))
    assert calls == []
    asyncio.run(client.aclose())


def test_no_training_window_means_no_training_capability(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    assert resolve_capabilities(caps_path) == ["llm.inference"]
    assert "model.training.qlora" not in resolve_capabilities(caps_path)


def test_authorized_window_declares_union(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    assert resolve_capabilities(caps_path) == ["llm.inference", "model.training.qlora"]


# ------------------------------------------------------- race elimination


@pytest.mark.asyncio
async def test_ten_heartbeats_after_training_registration_keep_training_capability(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    registry = LastWriterWinsRegistry()
    runtime = make_runtime(tmp_path, caps_path)

    # Training executor registers first (reads the SAME shared state).
    client = training_client(registry)
    await client.register_training_worker(worker_id=WORKER, capabilities_path=caps_path)
    await client.aclose()
    assert registry.capabilities(WORKER) == ["llm.inference", "model.training.qlora"]

    # Ten consecutive inference heartbeats must NOT drop the training capability.
    for _ in range(10):
        registry.apply(WORKER, metadata_capabilities(runtime), status="ONLINE")
    assert registry.capabilities(WORKER) == ["llm.inference", "model.training.qlora"]


@pytest.mark.asyncio
async def test_interleaved_heartbeat_and_registration_never_lose_training_capability(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    registry = LastWriterWinsRegistry()
    runtime = make_runtime(tmp_path, caps_path)

    for _ in range(5):
        registry.apply(WORKER, metadata_capabilities(runtime), status="ONLINE")
        assert "model.training.qlora" in registry.capabilities(WORKER)
        client = training_client(registry)
        await client.register_training_worker(worker_id=WORKER, capabilities_path=caps_path)
        await client.aclose()
        assert registry.capabilities(WORKER) == ["llm.inference", "model.training.qlora"]


@pytest.mark.asyncio
async def test_window_close_revokes_training_capability(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    runtime = make_runtime(tmp_path, caps_path)
    registry = LastWriterWinsRegistry()

    registry.apply(WORKER, metadata_capabilities(runtime), status="ONLINE")
    assert "model.training.qlora" in registry.capabilities(WORKER)

    # Close the window; the very next heartbeat (fresh read) revokes it.
    disable_training_capability(caps_path)
    registry.apply(WORKER, metadata_capabilities(runtime), status="ONLINE")
    assert registry.capabilities(WORKER) == ["llm.inference"]


# ------------------------------------------------------- invariants


def test_inference_capability_always_retained(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    assert "llm.inference" in resolve_capabilities(caps_path)  # default
    enable_training_capability(caps_path)
    assert "llm.inference" in resolve_capabilities(caps_path)  # enabled
    disable_training_capability(caps_path)
    assert "llm.inference" in resolve_capabilities(caps_path)  # disabled


def test_worker_status_stays_online_with_training_capability(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    runtime = make_runtime(tmp_path, caps_path)
    state = {"gpu": None, "local_inference": {"status": "online"}}
    request = WorkerHeartbeatRequest(**runtime._metadata(state, WorkerStatus.ONLINE))
    assert request.status == WorkerStatus.ONLINE
    assert {cap.value for cap in request.capabilities} == {"llm.inference", "model.training.qlora"}


def test_capabilities_are_deduplicated_and_stably_ordered() -> None:
    normalized = normalize_capabilities(
        ["model.training.qlora", "llm.inference", "llm.inference", "model.training.qlora"]
    )
    assert normalized == ["llm.inference", "model.training.qlora"]


def test_no_second_logical_worker_in_registry(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    registry = LastWriterWinsRegistry()
    runtime = make_runtime(tmp_path, caps_path)

    for _ in range(3):
        registry.apply(WORKER, metadata_capabilities(runtime), status="ONLINE")

    assert set(registry.workers.keys()) == {WORKER}
    assert len(registry.workers) == 1


def test_service_token_heartbeat_unaffected_by_capability_state(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"  # absent => default
    runtime = make_runtime(tmp_path, caps_path)
    state = {"gpu": None, "local_inference": {"status": "online"}}

    register_md = runtime._metadata(state, WorkerStatus.REGISTERING)
    heartbeat_md = runtime._metadata(state, WorkerStatus.ONLINE)

    assert [cap.value for cap in register_md["capabilities"]] == ["llm.inference"]
    assert [cap.value for cap in heartbeat_md["capabilities"]] == ["llm.inference"]
    assert register_md["status"] == WorkerStatus.REGISTERING
    assert heartbeat_md["status"] == WorkerStatus.ONLINE


def test_capability_state_never_stores_tokens(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    enable_training_capability(caps_path)
    raw = caps_path.read_text(encoding="utf-8")
    lowered = raw.lower()
    for secret in ("token", "bearer", "secret", "api_key", "password", "authorization"):
        assert secret not in lowered
    assert json.loads(raw) == {"capabilities": ["llm.inference", "model.training.qlora"]}


# ------------------------------------------------------- safe failure modes


def test_invalid_capability_state_safely_rejected(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    caps_path.write_text("{not valid json", encoding="utf-8")

    # Strict mode raises (training executor must not proceed on a bad file).
    with pytest.raises(CapabilityStateError):
        resolve_capabilities(caps_path, strict=True)

    # Non-strict mode (heartbeat) safely falls back to inference-only.
    assert resolve_capabilities(caps_path, strict=False) == ["llm.inference"]


def test_illegal_capability_cannot_be_enabled(tmp_path: Path) -> None:
    caps_path = tmp_path / "caps.state.json"
    with pytest.raises(CapabilityStateError):
        write_capabilities(caps_path, ["llm.inference", "model.training.full_finetune"])
    # The file must not have been written with the illegal capability.
    assert not caps_path.exists()


def test_training_gate_off_makes_zero_training_api_calls(tmp_path: Path) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(500)

    client = TrainingWorkerCloudClient.from_values(
        worker_id=WORKER, cloud_base_url=BASE, token="t", transport=httpx.MockTransport(handler)
    )
    config = TrainingConfig(training_enabled=False, worker_id=WORKER, cloud_base_url=BASE)
    worker = TrainingWorker(config, client)
    claim = TrainingJobClaim.model_validate(
        {
            "job_id": "00000000-0000-0000-0000-0000000000aa",
            "worker_id": WORKER,
            "claim_token": "c" * 64,
            "lease_expires_at": "2026-01-01T00:00:00+00:00",
            "dataset_id": "dataset-x",
            "base_model_id": "Qwen/Qwen3.5-9B",
            "training_method": "qlora",
            "output_model_name": "adapter-x",
            "config": {"max_steps": 10},
            "heartbeat_interval_seconds": 30,
        }
    )
    outcome = asyncio.run(worker.run_job(claim, dataset_dir=tmp_path))
    assert outcome.status == "training_disabled"
    assert calls == []
    asyncio.run(client.aclose())
