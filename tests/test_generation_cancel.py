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
from packages.inference_jobs.service import InferenceJobLeaseError, InferenceJobService
from packages.persistence.models import Base, GenerationCancellation, InferenceJob
from packages.providers.base import ProviderFailure, ProviderFailureKind
from packages.providers.local_worker import LocalWorkerProvider
from packages.schemas.chat import AgentResponse
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobPayload,
    InferenceJobResult,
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


def _create_job(session, *, session_id: str | None = None, status=InferenceJobStatus.QUEUED, trace_id=None, job_type="local_inference"):
    job = InferenceJob(
        request_id=uuid4(),
        trace_id=trace_id or uuid4(),
        status=status.value,
        job_type=job_type,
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
    from threading import Lock, RLock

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
    manager._generation_lock = Lock()
    manager._lifecycle_lock = RLock()
    manager._process = Mock(pid=1234, poll=Mock(return_value=None))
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
        payload=_payload().model_copy(update={"execution_timeout_seconds": 30}), model_alias="qwen-test",
    )
    with pytest.raises(GenerationCancelledError):
        worker.execute(claim)
    assert 0 < provider.chat_detailed.call_args.kwargs["timeout_seconds"] <= 22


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


def _queue_provider(factory, *, queue_max_wait):
    return LocalWorkerProvider(
        factory, claim_timeout_seconds=0.2, inference_timeout_seconds=60, lease_seconds=10, ttl_seconds=120,
        result_poll_interval_seconds=0.01, queue_max_wait_seconds=queue_max_wait,
    )


def _worker_busy_with_other_job(factory):
    with factory() as session:
        other = _create_job(session, session_id="other", status=InferenceJobStatus.CLAIMED)
        other.target_worker_id = "legacy-1"
        other.claimed_by_worker_id = "legacy-1"
        other.claimed_at = datetime.now(UTC)
        session.commit()


@pytest.mark.asyncio
async def test_queued_job_waits_past_claim_timeout_while_worker_serves_others(provider_session_factory):
    _registered_worker(provider_session_factory)
    _worker_busy_with_other_job(provider_session_factory)
    provider = _queue_provider(provider_session_factory, queue_max_wait=10)
    task = asyncio.create_task(provider.generate_with_timing(
        [{"role": "user", "content": "x"}], AgentResponse, str(uuid4()), session_id="queued"))
    await asyncio.sleep(0.8)
    assert not task.done()
    assert _job_for_session(provider_session_factory, "queued").status == InferenceJobStatus.QUEUED.value
    provider.cancel("queued")
    with pytest.raises(ProviderFailure) as exc:
        await task
    assert exc.value.kind == ProviderFailureKind.GENERATION_CANCELLED


@pytest.mark.asyncio
@pytest.mark.parametrize("busy, queue_max_wait", [(False, 10), (True, 0.5), (True, None)])
async def test_queued_job_still_times_out_when_worker_stalled_or_wait_bound_reached(
    provider_session_factory, busy, queue_max_wait,
):
    _registered_worker(provider_session_factory)
    if busy:
        _worker_busy_with_other_job(provider_session_factory)
    provider = _queue_provider(provider_session_factory, queue_max_wait=queue_max_wait)
    with pytest.raises(ProviderFailure) as exc:
        await asyncio.wait_for(provider.generate_with_timing(
            [{"role": "user", "content": "x"}], AgentResponse, str(uuid4()), session_id="stalled"), timeout=5)
    assert exc.value.kind == ProviderFailureKind.JOB_QUEUE_TIMEOUT
    assert _job_for_session(provider_session_factory, "stalled").status == InferenceJobStatus.EXPIRED.value


# --- Section 七: precise per-generation cancellation -------------------------


def test_cancel_by_generation_cancels_only_target_job(session):
    gen_a = uuid4()
    gen_b = uuid4()
    job_a = _create_job(session, session_id="s1", trace_id=gen_a)
    job_b = _create_job(session, session_id="s1", trace_id=gen_b)
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen_a) is True
    session.commit()
    assert session.get(InferenceJob, job_a.id).status == InferenceJobStatus.CANCELLED.value
    assert session.get(InferenceJob, job_b.id).status == InferenceJobStatus.QUEUED.value


def test_cancel_by_generation_leaves_other_session_untouched(session):
    gen = uuid4()
    job_s1 = _create_job(session, session_id="s1", trace_id=gen)
    job_s2 = _create_job(session, session_id="s2")
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen) is True
    session.commit()
    assert session.get(InferenceJob, job_s1.id).status == InferenceJobStatus.CANCELLED.value
    assert session.get(InferenceJob, job_s2.id).status == InferenceJobStatus.QUEUED.value


def test_cancel_by_generation_cancels_claimed_job(session):
    gen = uuid4()
    job = _create_job(session, session_id="s1", trace_id=gen, status=InferenceJobStatus.CLAIMED)
    job.claimed_by_worker_id = "w1"
    session.flush()
    assert InferenceJobService(session).cancel_by_generation("s1", gen) is True
    session.commit()
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.CANCELLED.value


def test_cancel_by_generation_is_idempotent(session):
    gen = uuid4()
    job = _create_job(session, session_id="s1", trace_id=gen)
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen) is True
    session.commit()
    # Re-cancel of a now-terminal job is a no-op and must not raise.
    assert service.cancel_by_generation("s1", gen) is False
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.CANCELLED.value


def test_cancel_by_generation_terminal_job_is_noop(session):
    gen = uuid4()
    job = _create_job(session, session_id="s1", trace_id=gen, status=InferenceJobStatus.SUCCEEDED)
    assert InferenceJobService(session).cancel_by_generation("s1", gen) is False
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.SUCCEEDED.value


def test_cancel_by_generation_invalid_params_returns_false(session):
    service = InferenceJobService(session)
    assert service.cancel_by_generation("", uuid4()) is False
    assert service.cancel_by_generation("s1", None) is False  # type: ignore[arg-type]


def test_cancel_by_generation_before_job_records_marker(session):
    gen = uuid4()
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen) is True
    session.commit()
    marker = session.get(GenerationCancellation, gen)
    assert marker is not None
    assert marker.session_id == "s1"
    assert marker.expires_at is not None
    assert marker.cancelled_at is not None


def test_create_consumes_cancellation_marker_and_cancels_job(session):
    gen = uuid4()
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen) is True
    session.commit()
    info = service.create(
        request_id=uuid4(),
        trace_id=gen,
        target_worker_id="w1",
        payload=_payload("s1"),
        model_alias="qwen-test",
        model_version_requirement=None,
    )
    assert info.status == InferenceJobStatus.CANCELLED
    assert info.error_code == InferenceErrorCode.JOB_CANCELLED
    assert session.get(GenerationCancellation, gen) is None


def test_create_without_marker_is_queued(session):
    gen = uuid4()
    info = InferenceJobService(session).create(
        request_id=uuid4(),
        trace_id=gen,
        target_worker_id="w1",
        payload=_payload("s1"),
        model_alias="qwen-test",
        model_version_requirement=None,
    )
    assert info.status == InferenceJobStatus.QUEUED
    assert info.error_code is None


def test_create_ignores_marker_for_different_session(session):
    gen = uuid4()
    session.add(
        GenerationCancellation(
            generation_id=gen,
            session_id="s2",
            cancelled_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(seconds=120),
        )
    )
    session.commit()
    info = InferenceJobService(session).create(
        request_id=uuid4(),
        trace_id=gen,
        target_worker_id="w1",
        payload=_payload("s1"),
        model_alias="qwen-test",
        model_version_requirement=None,
    )
    assert info.status == InferenceJobStatus.QUEUED
    marker = session.get(GenerationCancellation, gen)
    assert marker is not None
    assert marker.session_id == "s2"


def test_create_ignores_and_drops_expired_marker(session):
    gen = uuid4()
    session.add(
        GenerationCancellation(
            generation_id=gen,
            session_id="s1",
            cancelled_at=datetime.now(UTC) - timedelta(seconds=300),
            expires_at=datetime.now(UTC) - timedelta(seconds=10),
        )
    )
    session.commit()
    info = InferenceJobService(session).create(
        request_id=uuid4(),
        trace_id=gen,
        target_worker_id="w1",
        payload=_payload("s1"),
        model_alias="qwen-test",
        model_version_requirement=None,
    )
    assert info.status == InferenceJobStatus.QUEUED
    assert session.get(GenerationCancellation, gen) is None


def test_cancel_by_generation_does_not_overwrite_other_session_marker(session):
    gen = uuid4()
    session.add(
        GenerationCancellation(
            generation_id=gen,
            session_id="s2",
            cancelled_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(seconds=120),
        )
    )
    session.commit()
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen) is False
    session.commit()
    marker = session.get(GenerationCancellation, gen)
    assert marker is not None
    assert marker.session_id == "s2"


def test_cancel_by_generation_does_not_cancel_mismatched_session(session):
    gen = uuid4()
    job = _create_job(session, session_id="s1", trace_id=gen)
    # A caller for a different session cannot cancel this generation's job.
    InferenceJobService(session).cancel_by_generation("s2", gen)
    session.commit()
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.QUEUED.value


def test_cancel_by_generation_leaves_tts_job_untouched(session):
    text_gen = uuid4()
    text_job = _create_job(session, session_id="s1", trace_id=text_gen)
    tts_job = _create_job(session, session_id="s1", job_type="tts")
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", text_gen) is True
    session.commit()
    assert session.get(InferenceJob, text_job.id).status == InferenceJobStatus.CANCELLED.value
    assert session.get(InferenceJob, tts_job.id).status == InferenceJobStatus.QUEUED.value


def test_late_result_after_cancel_is_rejected(session):
    gen = uuid4()
    job = _create_job(session, session_id="s1", trace_id=gen, status=InferenceJobStatus.CLAIMED)
    job.claimed_by_worker_id = "w1"
    job.claim_token = "t" * 32
    job.claimed_at = datetime.now(UTC)
    job.lease_expires_at = datetime.now(UTC) + timedelta(seconds=120)
    session.flush()
    service = InferenceJobService(session)
    assert service.cancel_by_generation("s1", gen) is True
    session.commit()
    # A late-arriving result must not overwrite the cancelled state.
    with pytest.raises(InferenceJobLeaseError):
        service.complete(
            job.id,
            InferenceJobCompleteRequest(
                worker_id="w1",
                claim_token="t" * 32,
                result=InferenceJobResult(structured_output={"speech": "late"}),
            ),
        )
    assert session.get(InferenceJob, job.id).status == InferenceJobStatus.CANCELLED.value
