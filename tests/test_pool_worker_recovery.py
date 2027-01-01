"""Worker heartbeat/disconnect recovery: retry, auth-vs-transient, no masking."""

import pytest

from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudProtocolError,
    CloudUnavailableError,
)
from apps.local_model_worker.pool_worker import PoolWorker, _retry_transient
from packages.schemas.worker import WorkerStatus


class FakePool:
    def status(self):
        return {
            "models": [],
            "gpu": {"name": "RTX 5090", "used_mib": 0, "total_mib": 32607, "free_mib": 32607},
        }

    def refresh(self):
        pass

    def release(self, name):
        pass


@pytest.mark.asyncio
async def test_retry_transient_succeeds_after_outage():
    calls = []

    async def op():
        calls.append(1)
        if len(calls) < 3:
            raise CloudUnavailableError("outage")
        return "ok"

    assert await _retry_transient(op, base_delay=0.001, max_attempts=6) == "ok"
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_retry_transient_gives_up_after_attempts():
    calls = []

    async def op():
        calls.append(1)
        raise CloudUnavailableError("outage")

    with pytest.raises(CloudUnavailableError):
        await _retry_transient(op, base_delay=0.001, max_attempts=3)
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_retry_transient_does_not_retry_auth():
    calls = []

    async def op():
        calls.append(1)
        raise CloudAuthenticationError("bad token")

    with pytest.raises(CloudAuthenticationError):
        await _retry_transient(op, base_delay=0.001, max_attempts=3)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_retry_transient_does_not_retry_protocol():
    calls = []

    async def op():
        calls.append(1)
        raise CloudProtocolError("route not found")

    with pytest.raises(CloudProtocolError):
        await _retry_transient(op, base_delay=0.001, max_attempts=3)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_heartbeat_retries_transient_outage():
    statuses = []

    class Cloud:
        async def heartbeat(self, worker_id, request):
            statuses.append(request.status)
            if len(statuses) < 3:
                raise CloudUnavailableError("outage")
            return None

    await PoolWorker("pool", Cloud(), FakePool()).heartbeat()
    assert len(statuses) == 3
    assert statuses[-1] == WorkerStatus.ONLINE


@pytest.mark.asyncio
async def test_heartbeat_does_not_retry_auth():
    calls = []

    class Cloud:
        async def heartbeat(self, worker_id, request):
            calls.append(1)
            raise CloudAuthenticationError("bad token")

    with pytest.raises(CloudAuthenticationError):
        await PoolWorker("pool", Cloud(), FakePool()).heartbeat()
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_serve_offline_heartbeat_does_not_mask_original_error():
    class Cloud:
        async def heartbeat(self, worker_id, request):
            if request.status == WorkerStatus.OFFLINE:
                raise CloudUnavailableError("offline during shutdown")
            return None

        async def claim_inference_job(self, worker_id):
            raise CloudAuthenticationError("bad credential")

    worker = PoolWorker("pool", Cloud(), FakePool())
    with pytest.raises(CloudAuthenticationError):
        await worker.serve(idle_seconds=1, max_jobs=1)


@pytest.mark.asyncio
async def test_scoped_stop_finishes_claim_then_releases_models_without_claiming_again():
    calls = []

    class Cloud:
        async def heartbeat(self, worker_id, request):
            calls.append(request.status)

        async def claim_inference_job(self, worker_id):
            calls.append("claim")
            return "claimed"

    class Pool(LoadedModelPool):
        def release(self, name):
            calls.append(f"release:{name}")

    class Worker(PoolWorker):
        async def process(self, claim):
            assert claim == "claimed"
            calls.append("completed")

    await Worker("pool", Cloud(), Pool()).serve(idle_seconds=1, stop_requested=lambda: "completed" in calls)
    assert calls == [
        WorkerStatus.ONLINE, "claim", "completed", "release:qwen-test", "release:tts-test", "release:gte-test",
        WorkerStatus.OFFLINE,
    ]


class LoadedModelPool:
    def status(self):
        return {
            "models": [
                {"model_instance_id": "qwen-test", "loaded": True,
                 "display_name": "Qwen3.5-9B", "model_id": "Qwen/Qwen3.5-9B",
                 "state": "READY", "active_requests": 0},
                {"model_instance_id": "tts-test", "loaded": True,
                 "display_name": "Qwen3-TTS-12Hz-1.7B-VoiceDesign",
                 "model_id": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
                 "state": "READY", "active_requests": 0},
                # Embedding instance is served by the GTE manager and is not a
                # pool chat/speech capability, so it must not leak into loaded_model.
                {"model_instance_id": "gte-test", "loaded": True,
                 "display_name": "gte-Qwen2-1.5B-instruct",
                 "model_id": "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                 "state": "READY", "active_requests": 0},
            ],
            "gpu": {"name": "RTX 5090", "used_mib": 100, "total_mib": 32607, "free_mib": 32507},
        }


class ModelIdOnlyPool:
    def status(self):
        return {
            "models": [
                {"model_instance_id": "qwen-test", "loaded": True,
                 "display_name": None, "model_id": "Qwen/Qwen3.5-9B",
                 "state": "READY", "active_requests": 0},
            ],
            "gpu": {"name": "RTX 5090", "used_mib": 0, "total_mib": 32607, "free_mib": 32607},
        }


def test_metadata_reports_real_model_name_not_instance_id():
    meta = PoolWorker("pool", None, LoadedModelPool()).metadata()
    assert meta.loaded_model == "Qwen3.5-9B,Qwen3-TTS-12Hz-1.7B-VoiceDesign"
    assert "qwen-test" not in (meta.loaded_model or "")
    assert "tts-test" not in (meta.loaded_model or "")
    assert meta.capabilities == ["llm.inference", "tts"]


def test_metadata_falls_back_to_model_id_without_display_name():
    meta = PoolWorker("pool", None, ModelIdOnlyPool()).metadata()
    assert meta.loaded_model == "Qwen/Qwen3.5-9B"
    assert "qwen-test" not in (meta.loaded_model or "")
