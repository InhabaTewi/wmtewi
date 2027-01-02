import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from packages.inference_jobs.service import (
    EXACT_ONLY_JOB_TYPE,
    R12C10_TEST_MODE,
    InferenceJobNotFoundError,
    InferenceJobService,
)
from packages.persistence.models import InferenceJob
from packages.providers.base import ProviderFailure, ProviderFailureKind
from packages.schemas.inference import InferenceErrorCode, InferenceJobPayload, InferenceJobStatus
from packages.schemas.worker import GPU_POOL_VERSION, WorkerCapability, WorkerInfo, WorkerStatus
from packages.worker_nodes.service import WorkerRegistryService


@dataclass(frozen=True)
class LocalWorkerExecution:
    response: BaseModel
    timing_metadata: dict[str, int | None]


class LocalWorkerProvider:
    inference_job_type = "local_inference"
    inference_max_tokens: int | None = None
    inference_execution_timeout_seconds: int | None = None
    name = "local-worker"
    model_id = "local-worker"

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        claim_timeout_seconds: float,
        inference_timeout_seconds: float,
        lease_seconds: int,
        ttl_seconds: int,
        result_poll_interval_seconds: float,
        exact_test_worker_id: str | None = None,
        queue_max_wait_seconds: float | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.claim_timeout_seconds = claim_timeout_seconds
        self.inference_timeout_seconds = inference_timeout_seconds
        self.lease_seconds = lease_seconds
        self.ttl_seconds = ttl_seconds
        self.result_poll_interval_seconds = result_poll_interval_seconds
        self.exact_test_worker_id = exact_test_worker_id
        self.queue_max_wait_seconds = queue_max_wait_seconds
        self._last_queue_check = float("-inf")
        self._last_queue_moving = False

    async def health(self) -> bool:
        try:
            return await asyncio.to_thread(self._select_worker) is not None
        except SQLAlchemyError:
            return False

    async def availability_failure(self) -> ProviderFailure:
        try:
            workers = await asyncio.to_thread(self._list_workers)
        except SQLAlchemyError as exc:
            return self._failure(
                ProviderFailureKind.STORAGE_ERROR,
                "Local Worker provider is unavailable",
                exc,
            )
        inference_workers = [worker for worker in workers if WorkerCapability.LLM_INFERENCE in worker.capabilities]
        if any(
            worker.effective_status == WorkerStatus.DEGRADED
            or (worker.effective_status == WorkerStatus.ONLINE and worker.loaded_model is None)
            for worker in inference_workers
        ):
            return self._failure(ProviderFailureKind.MODEL_UNAVAILABLE, "Local Worker provider is unavailable")
        return self._failure(ProviderFailureKind.WORKER_UNAVAILABLE, "Local Worker provider is unavailable")

    async def generate(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        trace_id: str,
    ) -> BaseModel:
        return (await self.generate_with_timing(messages, response_schema, trace_id)).response

    async def generate_with_timing(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        trace_id: str,
        *,
        session_id: str | None = None,
    ) -> LocalWorkerExecution:
        provider_started = perf_counter()
        selection_started = perf_counter()
        try:
            worker = await asyncio.to_thread(self._select_worker)
        except SQLAlchemyError as exc:
            raise self._failure(
                ProviderFailureKind.STORAGE_ERROR,
                "Local Worker provider is unavailable",
                exc,
                timing_metadata={"local_worker_selection_ms": self._elapsed_ms(selection_started)},
            ) from exc
        selection_ms = self._elapsed_ms(selection_started)
        if worker is None:
            failure = await self.availability_failure()
            failure.trace_metadata["local_worker_selection_ms"] = selection_ms
            raise failure
        job_create_started = perf_counter()
        try:
            job_id = await asyncio.to_thread(
                self._create_job,
                worker,
                trace_id,
                messages,
                response_schema,
                session_id,
            )
        except SQLAlchemyError as exc:
            raise self._failure(
                ProviderFailureKind.STORAGE_ERROR,
                "Local Worker provider is unavailable",
                exc,
                timing_metadata={
                    "local_worker_selection_ms": selection_ms,
                    "job_create_ms": self._elapsed_ms(job_create_started),
                },
            ) from exc
        except ValueError as exc:
            raise self._failure(ProviderFailureKind.INVALID_REQUEST, "Invalid local inference request", exc) from exc
        claim_started = perf_counter()
        inference_started: float | None = None
        timing_metadata: dict[str, int | None] = {
            "local_worker_selection_ms": selection_ms,
            "job_create_ms": self._elapsed_ms(job_create_started),
            "job_queue_ms": None,
            "job_claim_ms": None,
            "local_inference_ms": None,
            "local_result_commit_ms": None,
        }
        try:
            while True:
                try:
                    job = await asyncio.to_thread(self._get_job, job_id)
                except SQLAlchemyError as exc:
                    raise self._failure(ProviderFailureKind.STORAGE_ERROR, "Local Worker provider is unavailable", exc) from exc
                if job.status == InferenceJobStatus.SUCCEEDED:
                    assert job.result is not None
                    if job.result.inference_ms is not None:
                        timing_metadata["local_inference_ms"] = job.result.inference_ms
                    timing_metadata["total_provider_ms"] = self._elapsed_ms(provider_started)
                    try:
                        return LocalWorkerExecution(
                            response=response_schema.model_validate(job.result.structured_output),
                            timing_metadata=timing_metadata,
                        )
                    except ValidationError as exc:
                        raise self._failure(
                            ProviderFailureKind.INVALID_STRUCTURED_RESULT,
                            "Local Worker returned invalid structured output",
                            exc,
                            timing_metadata=timing_metadata,
                        ) from exc
                if job.status in {InferenceJobStatus.FAILED, InferenceJobStatus.EXPIRED}:
                    raise self._failure_for_job(job.error_code, job.error_message, timing_metadata)
                if job.status == InferenceJobStatus.CANCELLED:
                    raise self._failure(
                        ProviderFailureKind.GENERATION_CANCELLED,
                        "Generation was cancelled",
                        timing_metadata=timing_metadata,
                    )
                if job.status == InferenceJobStatus.CLAIMED and inference_started is None:
                    inference_started = perf_counter()
                    timing_metadata["job_queue_ms"] = self._elapsed_ms(claim_started)
                timeout_seconds = self.inference_timeout_seconds if inference_started is not None else self.claim_timeout_seconds
                started = inference_started if inference_started is not None else claim_started
                elapsed = perf_counter() - started
                if elapsed >= timeout_seconds:
                    if inference_started is None and await self._queue_still_moving(worker.worker_id, job_id, elapsed):
                        timing_metadata["job_queue_extended"] = 1
                    else:
                        break
                await asyncio.sleep(self.result_poll_interval_seconds)
        except asyncio.CancelledError:
            try:
                await asyncio.to_thread(self._cancel_job, job_id)
            except (SQLAlchemyError, InferenceJobNotFoundError):
                pass
            raise
        try:
            await asyncio.to_thread(self._expire_job, job_id)
        except SQLAlchemyError as exc:
            raise self._failure(
                ProviderFailureKind.STORAGE_ERROR,
                "Local Worker provider is unavailable",
                exc,
                timing_metadata=timing_metadata,
            ) from exc
        kind = ProviderFailureKind.LOCAL_INFERENCE_TIMEOUT if inference_started is not None else ProviderFailureKind.JOB_QUEUE_TIMEOUT
        raise self._failure(kind, "Local inference job timed out", timing_metadata=timing_metadata)

    async def aclose(self) -> None:
        return None

    async def _queue_still_moving(self, worker_id: str, job_id, elapsed: float) -> bool:
        """A queued job may outlive the claim timeout only while the same Worker is visibly serving other jobs.

        A single-slot Worker serves concurrent conversations one at a time, so a healthy queue can exceed the
        short claim timeout. A stalled or offline Worker still fails after the claim timeout, and every wait stays
        bounded by ``queue_max_wait_seconds``.
        """
        if self.queue_max_wait_seconds is None or elapsed >= self.queue_max_wait_seconds:
            return False
        now = perf_counter()
        if now - self._last_queue_check < 1.0:
            return self._last_queue_moving
        self._last_queue_check = now
        try:
            self._last_queue_moving = await asyncio.to_thread(self._worker_serving_others, worker_id, job_id)
        except SQLAlchemyError:
            self._last_queue_moving = False
        return self._last_queue_moving

    def _worker_serving_others(self, worker_id: str, job_id) -> bool:
        if self._select_worker() is None:
            return False
        cutoff = datetime.now(UTC) - timedelta(seconds=self.claim_timeout_seconds)
        with self.session_factory() as session:
            return session.scalar(select(InferenceJob.id).where(
                InferenceJob.target_worker_id == worker_id,
                InferenceJob.id != job_id,
                or_(
                    InferenceJob.status == InferenceJobStatus.CLAIMED.value,
                    InferenceJob.claimed_at >= cutoff,
                    InferenceJob.completed_at >= cutoff,
                ),
            ).limit(1)) is not None

    def _select_worker(self) -> WorkerInfo | None:
        eligible = [
            worker
            for worker in self._list_workers()
            if worker.effective_status == WorkerStatus.ONLINE
            and worker.service_version != GPU_POOL_VERSION
            and (self.exact_test_worker_id is None or worker.worker_id == self.exact_test_worker_id)
            and WorkerCapability.LLM_INFERENCE in worker.capabilities
            and worker.loaded_model is not None
        ]
        if not eligible:
            return None
        return min(eligible, key=lambda worker: worker.worker_id)

    def _list_workers(self) -> list[WorkerInfo]:
        with self.session_factory() as session:
            return WorkerRegistryService(session).list()

    def _failure_for_job(
        self,
        error_code: InferenceErrorCode | None,
        _error_message: str | None,
        timing_metadata: dict[str, int | None] | None = None,
    ) -> ProviderFailure:
        kind = {
            InferenceErrorCode.WORKER_UNAVAILABLE: ProviderFailureKind.WORKER_UNAVAILABLE,
            InferenceErrorCode.MODEL_UNAVAILABLE: ProviderFailureKind.MODEL_UNAVAILABLE,
            InferenceErrorCode.JOB_EXPIRED: ProviderFailureKind.JOB_LEASE_EXPIRED,
            InferenceErrorCode.INFERENCE_TIMEOUT: ProviderFailureKind.LOCAL_INFERENCE_TIMEOUT,
            InferenceErrorCode.INFERENCE_ERROR: ProviderFailureKind.LOCAL_INFERENCE_ERROR,
            InferenceErrorCode.INVALID_RESULT: ProviderFailureKind.INVALID_STRUCTURED_RESULT,
            InferenceErrorCode.MODEL_MISMATCH: ProviderFailureKind.MODEL_MISMATCH,
        }.get(error_code, ProviderFailureKind.LOCAL_INFERENCE_ERROR)
        return self._failure(kind, "Local inference job failed", timing_metadata=timing_metadata)

    def _failure(
        self,
        kind: ProviderFailureKind,
        safe_message: str,
        cause: Exception | None = None,
        timing_metadata: dict[str, int | None] | None = None,
    ) -> ProviderFailure:
        return ProviderFailure(
            kind=kind,
            provider=self.name,
            safe_message=safe_message,
            cause=cause,
            trace_metadata=timing_metadata,
        )

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return round((perf_counter() - started) * 1000)

    def _create_job(
        self,
        worker: WorkerInfo,
        trace_id: str,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        session_id: str | None = None,
    ):
        with self.session_factory() as session:
            exact = self.exact_test_worker_id is not None
            if exact and worker.worker_id != self.exact_test_worker_id:
                raise ValueError("Worker is not the configured R12-C test target")
            trace_uuid = UUID(trace_id)
            payload = InferenceJobPayload(
                messages=messages,
                response_schema={"name": response_schema.__name__, "schema": response_schema.model_json_schema()},
                job_type=EXACT_ONLY_JOB_TYPE if exact else self.inference_job_type,
                evaluation_mode=R12C10_TEST_MODE if exact else None,
                session_id=session_id,
                max_tokens=self.inference_max_tokens,
                execution_timeout_seconds=self.inference_execution_timeout_seconds,
            )
            if exact:
                if session.get_bind().dialect.name == "postgresql":
                    lock_key = int.from_bytes(trace_uuid.bytes[:8], byteorder="big", signed=True)
                    session.execute(select(func.pg_advisory_xact_lock(lock_key)))
                existing = session.scalars(
                    select(InferenceJob).where(
                        InferenceJob.request_id == trace_uuid,
                        InferenceJob.job_type == EXACT_ONLY_JOB_TYPE,
                        InferenceJob.request_payload["evaluation_mode"].as_string() == R12C10_TEST_MODE,
                    )
                ).all()
                if len(existing) > 1:
                    raise ValueError("Duplicate R12-C test request IDs already exist")
                if existing:
                    job = existing[0]
                    if (
                        job.target_worker_id != worker.worker_id
                        or job.request_payload != payload.model_dump(mode="json")
                        or job.model_alias != worker.model_alias
                        or job.model_version_requirement != worker.model_version
                    ):
                        raise ValueError("Conflicting R12-C test request replay")
                    return job.id
            job = InferenceJobService(
                session,
                lease_seconds=self.lease_seconds,
                ttl_seconds=self.ttl_seconds,
            ).create(
                request_id=trace_uuid if exact else uuid4(),
                trace_id=trace_uuid,
                target_worker_id=worker.worker_id,
                payload=payload,
                model_alias=worker.model_alias,
                model_version_requirement=worker.model_version,
            )
            session.commit()
            return job.id

    def _get_job(self, job_id):
        with self.session_factory() as session:
            return InferenceJobService(session).get(job_id)

    def _expire_job(self, job_id) -> None:
        with self.session_factory() as session:
            query = select(InferenceJob).where(InferenceJob.id == job_id)
            if session.get_bind().dialect.name == "postgresql":
                query = query.with_for_update()
            job = session.scalar(query)
            if self.exact_test_worker_id is not None and job is not None and job.status == InferenceJobStatus.CLAIMED.value:
                return
            if job is not None and job.status in {InferenceJobStatus.QUEUED.value, InferenceJobStatus.CLAIMED.value}:
                job.status = InferenceJobStatus.EXPIRED.value
                job.error_code = "JOB_EXPIRED"
                job.error_message = "Local inference job timed out"
                job.failed_at = datetime.now(UTC)
                session.commit()

    def _cancel_job(self, job_id) -> None:
        with self.session_factory() as session:
            InferenceJobService(session).cancel(job_id)
            session.commit()

    def cancel(self, session_id: str) -> bool:
        """Cancel the in-flight generation(s) for a session (Core-side, local-only)."""
        if not session_id:
            return False
        with self.session_factory() as session:
            return InferenceJobService(session).cancel_by_session(session_id)