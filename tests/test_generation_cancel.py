"""Stop-generation (section 四) tests: DB cancellation, provider cancellation, worker abort."""

import asyncio
import os
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from apps.local_model_worker.gpu_local_providers import QwenProvider
from apps.local_model_worker.gpu_pool import ModelSpec, MultiModelManager
from apps.local_model_worker.pool_worker import GenerationCancelledError, PoolWorker
from apps.local_model_worker.r12c_model_service import ModelServiceError, ModelServiceManager
from packages.inference_jobs.service import InferenceJobService
from packages.persistence.models import Base, InferenceJob
from packages.providers.base import ProviderFailure, ProviderFailureKind
from packages.providers.local_worker import LocalWorkerProvider
from packages.schemas.chat import AgentResponse
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobPayload,
    InferenceJobStatus,
)
from packages.schemas.worker import WorkerCapability, WorkerRegisterRequest
from packages.worker_nodes.service import WorkerRegistryService


def _payload(session_id: str | None = None) -> InferenceJobPayload:
    return InferenceJobPayload(
        messages=[{"role": "user", "content": "hi"}],
        response_schema={"name": "AgentResponse"},
        session_id=session_id,
    )


def _create_job(session, *, session_id: str | None = None, status=InferenceJobStatus.QUEUED):
    job = InferenceJob(
        request_id=uuid4(),
        trace_id=uuid4(),
        status=status.value,
        job_type="local_inference",
        target_worker_id="w1",
        model_alias="qwen-test",
        request_payload=_payload(session_id).model_dump(mode="json"),
        queued_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(seconds=120),
    )
    session.add(job)
    session.flush()
    return job


def test_cancel_transitions_queued_job_to_cancelled(session):
    job = _create_job(session, session_id="s1")
    info = InferenceJobService(session).cancel(job.id)
    assert info.status == InferenceJobStatus.CANCELLED
    assert info.error_code == InferenceErrorCode.JOB_CANCELLED
    assert info.failed_at is not None and info.completed_at is None
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.CANCELLED.value


def test_cancel_ignores_terminal_jobs(session):
    job = _create_job(session, status=InferenceJobStatus.SUCCEEDED)
    info = InferenceJobService(session).cancel(job.id)
    assert info.status == InferenceJobStatus.SUCCEEDED
    assert info.error_code != InferenceErrorCode.JOB_CANCELLED


def test_cancel_by_session_cancels_only_matching_jobs(session):
    match_a = _create_job(session, session_id="s1")
    match_b = _create_job(session, session_id="s1")
    other = _create_job(session, session_id="s2")
    service = InferenceJobService(session)
    assert service.cancel_by_session("s1") is True
    session.commit()
    for job_id in (match_a.id, match_b.id):
        assert session.get(InferenceJob, job_id).status == InferenceJobStatus.CANCELLED.value
    assert session.get(InferenceJob, other.id).status == InferenceJobStatus.QUEUED.value


def test_cancel_by_session_empty_or_unknown_returns_false(session):
    _create_job(session, session_id="s1")
    service = InferenceJobService(session)
    assert service.cancel_by_session("") is False
    assert service.cancel_by_session("missing") is False


def test_cancel_by_session_cancels_claimed_job(session):
    job = _create_job(session, session_id="s1")
    job.status = InferenceJobStatus.CLAIMED.value
    job.claimed_by_worker_id = "w1"
    session.flush()
    assert InferenceJobService(session).cancel_by_session("s1") is True
    session.commit()
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.CANCELLED.value


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows model weights path")
def test_pool_cancel_aborts_active_runtime():
    provider = Mock()
    spec = ModelSpec(
        model_id="qwen", model_type="llm", model_instance_id="qwen-test", provider="llama.cpp",
        weights=Path("C:/tmp/model.gguf"), launch={}, port=25111, budget_mib=1000,
    )
    pool = MultiModelManager(lambda: {})
    pool.register(spec, provider)
    pool.cancel("qwen-test")
    provider.cancel_active.assert_called_once()


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows model weights path")
def test_pool_cancel_ignores_runtime_without_cancel():
    class BareProvider:
        pass

    spec = ModelSpec(
        model_id="qwen", model_type="llm", model_instance_id="qwen-test", provider="llama.cpp",
        weights=Path("C:/tmp/model.gguf"), launch={}, port=25111, budget_mib=1000,
    )
    pool = MultiModelManager(lambda: {})
    pool.register(spec, BareProvider())  # no cancel_active
    pool.cancel("qwen-test")  # must not raise


def test_model_service_cancel_active_closes_client():
    manager = object.__new__(ModelServiceManager)
    manager._active_client = client = Mock()
    manager.cancel_active()
    client.close.assert_called_once()


def test_chat_detailed_raises_cancelled_when_client_closed():
    class StubManager(ModelServiceManager):
        @property
        def pid(self) -> int:
            return 1234

        def _client(self):
            return self._fake

    fake = Mock()
    fake.is_closed = False

    def _post_raises(*args, **kwargs):
        fake.is_closed = True
        raise httpx.ReadError("closed")

    fake.post.side_effect = _post_raises
    manager = StubManager.__new__(StubManager)
    manager.config = Mock(max_tokens=100, alias="qwen", generation_timeout_seconds=5)
    manager._verified_pid = 1234
    manager._active_client = None
    manager._fake = fake

    with pytest.raises(ModelServiceError) as exc:
        manager.chat_detailed([{"role": "user", "content": "hi"}], max_tokens=10)
    assert str(exc.value) == "MODEL_GENERATION_CANCELLED"


def test_pool_worker_execute_converts_cancellation():
    provider = object.__new__(QwenProvider)
    provider.chat_detailed = Mock(side_effect=ModelServiceError("MODEL_GENERATION_CANCELLED"))

    class FakePool:
        def __init__(self):
            spec = Mock()
            spec.model_id = "qwen"
            spec.provider = "llama.cpp"
            slot = Mock()
            slot.spec = spec
            self.slots = {"qwen-test": slot}

        @contextmanager
        def lease(self, instance, *, timeout):
            yield provider

    pool = FakePool()
    worker = PoolWorker("w1", cloud=Mock(), pool=pool)
    claim = InferenceJobClaim(
        id=uuid4(), request_id=uuid4(), trace_id=uuid4(), worker_id="w1",
        claim_token="t" * 32, lease_expires_at=datetime.now(UTC) + timedelta(seconds=60),
        payload=_payload(), model_alias="qwen-test",
    )
    with pytest.raises(GenerationCancelledError):
        worker.execute(claim)


@pytest.fixture
def provider_session_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'cancel.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _registered_worker(factory):
    with factory() as session:
        WorkerRegistryService(session).register(WorkerRegisterRequest(
            worker_id="legacy-1", capabilities=[WorkerCapability.LLM_INFERENCE],
            capability_statuses={WorkerCapability.LLM_INFERENCE: "running"},
            loaded_model="qwen-model", model_alias="qwen-test", model_version="v1",
            service_version="legacy",
        ))
        worker = WorkerRegistryService(session).get("legacy-1")
        session.commit()
        return worker


def _job_for_session(factory, session_id):
    with factory() as session:
        return session.scalar(select(InferenceJob).where(
            InferenceJob.request_payload["session_id"].as_string() == session_id
        ))


def test_create_job_stores_session_id(provider_session_factory):
    worker = _registered_worker(provider_session_factory)
    provider = LocalWorkerProvider(
        provider_session_factory, claim_timeout_seconds=5, inference_timeout_seconds=5,
        lease_seconds=10, ttl_seconds=120, result_poll_interval_seconds=0.01,
    )
    job_id = provider._create_job(worker, str(uuid4()), [{"role": "user", "content": "x"}], AgentResponse, "s1")
    with provider_session_factory() as session:
        job = session.get(InferenceJob, job_id)
        assert job.request_payload["session_id"] == "s1"


@pytest.mark.asyncio
async def test_generate_with_timing_raises_generation_cancelled(provider_session_factory):
    worker = _registered_worker(provider_session_factory)
    provider = LocalWorkerProvider(
        provider_session_factory, claim_timeout_seconds=60, inference_timeout_seconds=60,
        lease_seconds=10, ttl_seconds=120, result_poll_interval_seconds=0.01,
    )
    task = asyncio.create_task(
        provider.generate_with_timing(
            [{"role": "user", "content": "x"}], AgentResponse, str(uuid4()), session_id="s1"
        )
    )
    # Wait for the job to be created, then cancel it.
    for _ in range(500):
        if _job_for_session(provider_session_factory, "s1") is not None:
            break
        await asyncio.sleep(0.01)
    assert provider.cancel("s1") is True
    with pytest.raises(ProviderFailure) as exc:
        await task
    assert exc.value.kind == ProviderFailureKind.GENERATION_CANCELLED
    assert exc.value.retryable is False and exc.value.fallback_eligible is False
