"""Offline tests for the R7 worker lifecycle integration (T09-25D-3B-R8).

These tests exercise the Windows-adapted R7 mechanism — the shared capability
store, the per-worker token store with ACL restriction, and the sole-registrant
runtime wiring — using only temp paths and synthetic tokens. No production
registry, worker, token, or network is involved.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.gpu_worker.config import WorkerSettings
from apps.gpu_worker.gpu_probe import GpuMetadata
from apps.gpu_worker.runtime import WorkerRuntime
from apps.gpu_worker.worker_capabilities import (
    CapabilityStateError,
    WorkerCapabilityStore,
    capabilities_for,
)
from apps.gpu_worker.worker_token import WorkerTokenStore, restrict_file_acl
from apps.local_model_worker.config import WorkerConfig
from apps.local_model_worker.runtime import LocalWorkerRuntime
from packages.schemas.worker import WorkerCapability


# ---------------------------------------------------------------------------
# WorkerTokenStore
# ---------------------------------------------------------------------------


def test_token_write_read_roundtrip(tmp_path: Path) -> None:
    store = WorkerTokenStore(tmp_path / "token.txt")
    store.write("  synthetic-token-123  ")
    assert store.read() == "synthetic-token-123"


def test_token_write_refuses_empty(tmp_path: Path) -> None:
    store = WorkerTokenStore(tmp_path / "token.txt")
    with pytest.raises(ValueError):
        store.write("")
    with pytest.raises(ValueError):
        store.write("   ")
    assert store.read() is None


def test_token_write_overwrites(tmp_path: Path) -> None:
    store = WorkerTokenStore(tmp_path / "token.txt")
    store.write("first")
    store.write("second")
    assert store.read() == "second"


def test_token_read_missing_returns_none(tmp_path: Path) -> None:
    store = WorkerTokenStore(tmp_path / "does-not-exist.txt")
    assert store.read() is None


def test_token_clear_removes_file(tmp_path: Path) -> None:
    path = tmp_path / "token.txt"
    store = WorkerTokenStore(path)
    store.write("secret")
    assert path.exists()
    store.clear()
    assert not path.exists()


def test_token_write_applies_acl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "token.txt"
    calls: list[Path] = []
    monkeypatch.setattr("apps.gpu_worker.worker_token.restrict_file_acl", lambda p: calls.append(p))
    store = WorkerTokenStore(path)
    store.write("secret")
    assert calls == [path]


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL enforcement")
def test_restrict_file_acl_windows(tmp_path: Path) -> None:
    path = tmp_path / "token.txt"
    path.write_text("secret", encoding="utf-8")
    restrict_file_acl(path)
    result = subprocess.run(["icacls", str(path)], capture_output=True, text=True)
    assert result.returncode == 0
    user = os.environ.get("USERNAME", "").lower()
    assert user and user in result.stdout.lower()


# ---------------------------------------------------------------------------
# WorkerCapabilityStore
# ---------------------------------------------------------------------------


def test_training_disabled_by_default(tmp_path: Path) -> None:
    store = WorkerCapabilityStore(tmp_path / "state.json")
    assert store.training_enabled() is False
    assert store.current_capabilities() == [WorkerCapability.LLM_INFERENCE]


def test_set_training_enabled_adds_qlora(tmp_path: Path) -> None:
    store = WorkerCapabilityStore(tmp_path / "state.json")
    store.set_training_enabled(True)
    assert store.training_enabled() is True
    assert store.current_capabilities() == [
        WorkerCapability.LLM_INFERENCE,
        WorkerCapability.MODEL_TRAINING_QLORA,
    ]


def test_set_training_enabled_false_reverts(tmp_path: Path) -> None:
    store = WorkerCapabilityStore(tmp_path / "state.json")
    store.set_training_enabled(True)
    store.set_training_enabled(False)
    assert store.training_enabled() is False
    assert store.current_capabilities() == [WorkerCapability.LLM_INFERENCE]


def test_capabilities_for_union() -> None:
    assert capabilities_for(False) == [WorkerCapability.LLM_INFERENCE]
    assert capabilities_for(True) == [
        WorkerCapability.LLM_INFERENCE,
        WorkerCapability.MODEL_TRAINING_QLORA,
    ]


def test_corrupt_state_raises(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = WorkerCapabilityStore(path)
    with pytest.raises(CapabilityStateError):
        store.training_enabled()


def test_legacy_list_format_raises(tmp_path: Path) -> None:
    # R5 stored a capabilities list; R7 requires a training_enabled boolean.
    path = tmp_path / "state.json"
    path.write_text('{"capabilities": ["llm.inference"]}', encoding="utf-8")
    store = WorkerCapabilityStore(path)
    with pytest.raises(CapabilityStateError):
        store.training_enabled()


# ---------------------------------------------------------------------------
# WorkerRuntime sole-registrant wiring
# ---------------------------------------------------------------------------


class _FakeProbe:
    def __init__(self, result: GpuMetadata) -> None:
        self.result = result

    def probe(self) -> GpuMetadata:
        return self.result


class _FakeClient:
    def __init__(self, worker_token: str | None) -> None:
        self.worker_token = worker_token
        self.register_calls = 0

    async def register(self, request):
        self.register_calls += 1
        return SimpleNamespace(heartbeat_interval_seconds=10, worker_token=self.worker_token)

    async def heartbeat(self, worker_id, request):
        return SimpleNamespace(heartbeat_interval_seconds=10)

    async def aclose(self) -> None:
        pass


def _runtime(tmp_path: Path, worker_token: str | None) -> WorkerRuntime:
    settings = WorkerSettings(
        cloud_base_url="https://cloud.example",
        service_token="secret",
        _env_file=None,
        capability_state_path=tmp_path / "cap.json",
        worker_token_path=tmp_path / "token.txt",
    )
    return WorkerRuntime(
        settings,
        _FakeClient(worker_token),
        _FakeProbe(GpuMetadata("NVIDIA GeForce RTX 5090", 1, 32607, 1024, 31583)),
    )


@pytest.mark.asyncio
async def test_runtime_persists_worker_token(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path, "per-worker-secret")
    await runtime.run_once()
    assert WorkerTokenStore(tmp_path / "token.txt").read() == "per-worker-secret"


@pytest.mark.asyncio
async def test_runtime_does_not_persist_without_token(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path, None)
    await runtime.run_once()
    assert WorkerTokenStore(tmp_path / "token.txt").read() is None


@pytest.mark.asyncio
async def test_runtime_advertises_inference_only_when_training_off(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path, None)
    state = await runtime._probe_state()
    metadata = runtime._metadata(state)
    assert metadata["capabilities"] == [WorkerCapability.LLM_INFERENCE]


# ---------------------------------------------------------------------------
# LocalWorkerRuntime (production heartbeat) token persistence
# ---------------------------------------------------------------------------


def _make_config(tmp_path: Path) -> WorkerConfig:
    return WorkerConfig(
        worker_id="windows-rtx5090-01",
        worker_token_file=tmp_path / "service_token.txt",
        cloud_base_url="https://cloud.example",
    )


class _FakeInference:
    async def health(self, model_alias: str) -> tuple[bool, list[str]]:
        return True, [model_alias]


def test_local_runtime_persist_worker_token(tmp_path: Path) -> None:
    token_path = tmp_path / "worker_token.txt"
    runtime = LocalWorkerRuntime(
        _make_config(tmp_path),
        None,
        _FakeInference(),
        repo_root=tmp_path,
        token_store=WorkerTokenStore(token_path),
    )
    runtime.persist_worker_token("shared-token")
    assert WorkerTokenStore(token_path).read() == "shared-token"


def test_local_runtime_persist_skips_none(tmp_path: Path) -> None:
    token_path = tmp_path / "worker_token.txt"
    runtime = LocalWorkerRuntime(
        _make_config(tmp_path),
        None,
        _FakeInference(),
        repo_root=tmp_path,
        token_store=WorkerTokenStore(token_path),
    )
    runtime.persist_worker_token(None)
    assert WorkerTokenStore(token_path).read() is None
