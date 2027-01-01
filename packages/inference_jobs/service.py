import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from packages.auth import hash_auth_token
from packages.persistence.models import (
    GenerationCancellation,
    InferenceJob,
    InteractionTrace,
    Message,
    R12C13RequestExecution,
)
from packages.schemas.chat import AgentResponse
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobInfo,
    InferenceJobPayload,
    InferenceJobResult,
    InferenceJobStatus,
    PERSONAL_EXTRACTION_JOB,
)

EXACT_ONLY_JOB_TYPE = "r12c_exact_only"
R12C10_TEST_MODE = "r12c10"
CLAIM_DIGEST_PREFIX = "sha256:"


class InferenceJobNotFoundError(Exception):
    pass


class InferenceJobLeaseError(Exception):
    pass


class InferenceJobService:
    def __init__(
        self, session: Session, *, lease_seconds: int = 150, ttl_seconds: int = 180,
        scope_claim_validation_expiry: bool = False,
    ) -> None:
        self.session = session
        self.lease_seconds = lease_seconds
        self.ttl_seconds = ttl_seconds
        self.scope_claim_validation_expiry = scope_claim_validation_expiry

    def list_r12c10_jobs(self, worker_id: str, now: datetime | None = None) -> list[UUID]:
        timestamp = now or datetime.now(UTC)
        query = (
            select(InferenceJob.id)
            .where(
                InferenceJob.target_worker_id == worker_id,
                InferenceJob.job_type == EXACT_ONLY_JOB_TYPE,
                InferenceJob.status == InferenceJobStatus.QUEUED.value,
                InferenceJob.expires_at > timestamp,
                InferenceJob.request_payload["evaluation_mode"].as_string() == R12C10_TEST_MODE,
            )
            .order_by(InferenceJob.created_at, InferenceJob.id)
            .limit(20)
        )
        return list(self.session.scalars(query))

    def create(
        self,
        *,
        request_id: UUID,
        trace_id: UUID,
        target_worker_id: str,
        payload: InferenceJobPayload,
        model_alias: str | None,
        model_version_requirement: str | None,
        now: datetime | None = None,
    ) -> InferenceJobInfo:
        timestamp = now or datetime.now(UTC)
        marker = self.session.get(GenerationCancellation, trace_id)
        honour_cancel = False
        if marker is not None:
            marker_expiry = self._as_utc(marker.expires_at) if marker.expires_at is not None else None
            if marker.session_id == payload.session_id and (marker_expiry is None or marker_expiry > timestamp):
                # A cancel arrived before the job was created: honor it now.
                honour_cancel = True
                self.session.delete(marker)
            elif marker_expiry is not None and marker_expiry <= timestamp:
                # Stale marker: drop it so it cannot cancel a later legitimate job.
                self.session.delete(marker)
            # Otherwise the marker belongs to a different session; leave it intact.
        job = InferenceJob(
            request_id=request_id,
            trace_id=trace_id,
            status=(
                InferenceJobStatus.CANCELLED.value
                if honour_cancel
                else InferenceJobStatus.QUEUED.value
            ),
            job_type=payload.job_type if payload.job_type in {EXACT_ONLY_JOB_TYPE, PERSONAL_EXTRACTION_JOB} else "local_inference",
            target_worker_id=target_worker_id,
            model_alias=model_alias,
            model_version_requirement=model_version_requirement,
            request_payload=payload.model_dump(mode="json"),
            queued_at=timestamp,
            expires_at=timestamp + timedelta(seconds=self.ttl_seconds),
            error_code=InferenceErrorCode.JOB_CANCELLED.value if honour_cancel else None,
            error_message="User cancelled generation" if honour_cancel else None,
            failed_at=timestamp if honour_cancel else None,
        )
        self.session.add(job)
        self.session.flush()
        return self._to_info(job)

    def claim(
        self, worker_id: str, now: datetime | None = None, *, job_id: UUID | None = None,
        exact_only: bool = False,
    ) -> InferenceJobClaim | None:
        if exact_only and job_id is None:
            raise ValueError("An exact-only claim requires a job ID")
        timestamp = now or datetime.now(UTC)
        self.expire_due(
            timestamp,
            job_id=job_id,
            worker_id=worker_id if job_id is not None else None,
            exclude_exact_only=job_id is None,
            only_exact_only=exact_only,
        )
        query: Select[tuple[InferenceJob]] = (
            select(InferenceJob)
            .where(
                InferenceJob.status == InferenceJobStatus.QUEUED.value,
                InferenceJob.target_worker_id == worker_id,
                InferenceJob.expires_at > timestamp,
            )
            .order_by(InferenceJob.job_type == PERSONAL_EXTRACTION_JOB, InferenceJob.created_at, InferenceJob.id)
            .limit(1)
        )
        if job_id is not None:
            query = query.where(InferenceJob.id == job_id)
            if exact_only:
                query = query.where(InferenceJob.job_type == EXACT_ONLY_JOB_TYPE)
        else:
            query = query.where(InferenceJob.job_type != EXACT_ONLY_JOB_TYPE)
        if self.session.bind is not None and self.session.bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
        job = self.session.scalar(query)
        if job is None:
            return None
        token = secrets.token_urlsafe(32)
        job.status = InferenceJobStatus.CLAIMED.value
        job.claimed_by_worker_id = worker_id
        job.claim_token = (
            CLAIM_DIGEST_PREFIX + hash_auth_token(token) if job.job_type == EXACT_ONLY_JOB_TYPE else token
        )
        job.claimed_at = timestamp
        job.lease_expires_at = timestamp + timedelta(seconds=self.lease_seconds)
        execution = self._r12c13_execution(job)
        if execution is not None:
            self._finish_r12c13_trace(job, execution)
        self.session.flush()
        return InferenceJobClaim(
            id=job.id,
            request_id=job.request_id,
            trace_id=job.trace_id,
            worker_id=worker_id,
            claim_token=token,
            lease_expires_at=job.lease_expires_at,
            payload=InferenceJobPayload.model_validate(job.request_payload),
            model_alias=job.model_alias,
            model_version_requirement=job.model_version_requirement,
        )

    def complete(self, job_id: UUID, request: InferenceJobCompleteRequest, now: datetime | None = None) -> InferenceJobInfo:
        existing = self._lock_job(job_id)
        if existing is not None and (
            existing.status == InferenceJobStatus.SUCCEEDED.value
            or (
                existing.status == InferenceJobStatus.FAILED.value
                and existing.error_code in {
                    InferenceErrorCode.INVALID_RESULT.value, InferenceErrorCode.MODEL_MISMATCH.value,
                }
            )
        ):
            if (
                existing.claimed_by_worker_id != request.worker_id
                or existing.claim_token is None
                or not self._claim_token_matches(existing.claim_token, request.claim_token)
                or existing.result_payload != request.result.model_dump(mode="json")
            ):
                raise InferenceJobLeaseError(job_id)
            return self._to_info(existing)
        job = self._valid_claim(job_id, request.worker_id, request.claim_token, now)
        timestamp = now or datetime.now(UTC)
        execution = self._r12c13_execution(job)
        response = None
        if execution is not None:
            expected_model = job.request_payload.get("requested_model")
            if (
                not expected_model or request.result.model != expected_model
                or not job.model_version_requirement or request.result.model_version != job.model_version_requirement
            ):
                job.status = InferenceJobStatus.FAILED.value
                job.error_code = InferenceErrorCode.MODEL_MISMATCH.value
                job.error_message = "Result model does not match the requested model"
                job.result_payload = request.result.model_dump(mode="json")
                job.failed_at = timestamp
                self._finish_r12c13_trace(job, execution)
                self.session.flush()
                return self._to_info(job)
            try:
                response = AgentResponse.model_validate(request.result.structured_output)
            except ValidationError:
                job.status = InferenceJobStatus.FAILED.value
                job.error_code = InferenceErrorCode.INVALID_RESULT.value
                job.error_message = "Invalid structured result"
                job.result_payload = request.result.model_dump(mode="json")
                job.failed_at = timestamp
                self._finish_r12c13_trace(job, execution)
                self.session.flush()
                return self._to_info(job)
        job.status = InferenceJobStatus.SUCCEEDED.value
        job.result_payload = request.result.model_dump(mode="json")
        job.completed_at = timestamp
        if execution is not None:
            assert response is not None
            self._finish_r12c13_trace(job, execution, response)
        self.session.flush()
        return self._to_info(job)

    def fail(self, job_id: UUID, request: InferenceJobFailRequest, now: datetime | None = None) -> InferenceJobInfo:
        existing = self._lock_job(job_id)
        if existing is not None and existing.status == InferenceJobStatus.FAILED.value:
            if (
                existing.claimed_by_worker_id != request.worker_id
                or existing.claim_token is None
                or not self._claim_token_matches(existing.claim_token, request.claim_token)
                or existing.error_code != request.error_code.value
                or existing.error_message != request.error_message
            ):
                raise InferenceJobLeaseError(job_id)
            return self._to_info(existing)
        job = self._valid_claim(job_id, request.worker_id, request.claim_token, now)
        timestamp = now or datetime.now(UTC)
        job.status = InferenceJobStatus.FAILED.value
        job.error_code = request.error_code.value
        job.error_message = request.error_message
        job.failed_at = timestamp
        execution = self._r12c13_execution(job)
        if execution is not None:
            self._finish_r12c13_trace(job, execution)
        self.session.flush()
        return self._to_info(job)

    def get(self, job_id: UUID) -> InferenceJobInfo:
        job = self.session.get(InferenceJob, job_id)
        if job is None:
            raise InferenceJobNotFoundError(job_id)
        return self._to_info(job)

    def cancel(self, job_id: UUID, *, reason: str = "User cancelled generation") -> InferenceJobInfo:
        """Transition an in-flight job to CANCELLED; terminal jobs are left unchanged."""
        job = self._lock_job(job_id)
        if job is None:
            raise InferenceJobNotFoundError(job_id)
        if job.status not in {InferenceJobStatus.QUEUED.value, InferenceJobStatus.CLAIMED.value}:
            return self._to_info(job)
        timestamp = datetime.now(UTC)
        job.status = InferenceJobStatus.CANCELLED.value
        job.error_code = InferenceErrorCode.JOB_CANCELLED.value
        job.error_message = reason
        job.failed_at = timestamp
        execution = self._r12c13_execution(job)
        if execution is not None:
            self._finish_r12c13_trace(job, execution)
        self.session.flush()
        return self._to_info(job)

    def cancel_by_session(self, session_id: str) -> bool:
        """Cancel every QUEUED/CLAIMED job whose payload names the given session."""
        if not session_id:
            return False
        jobs = self.session.scalars(
            select(InferenceJob).where(
                InferenceJob.status.in_(
                    [InferenceJobStatus.QUEUED.value, InferenceJobStatus.CLAIMED.value]
                )
            )
        ).all()
        cancelled = False
        for job in jobs:
            payload = job.request_payload or {}
            if payload.get("session_id") == session_id:
                self.cancel(job.id)
                cancelled = True
        if cancelled:
            self.session.commit()
        return cancelled

    def cancel_by_generation(self, session_id: str, generation_id: UUID, *, mark_pending: bool = False) -> bool:
        """Cancel only the in-flight job(s) for a single generation.

        ``generation_id`` is the per-generation ``trace_id`` assigned to the job.
        Unlike :meth:`cancel_by_session`, this never touches other jobs in the
        same session (independent requests, TTS, other users' work, etc.).

        When no job for the generation exists yet — the send request is still
        assembling context — a short-lived :class:`GenerationCancellation` marker
        is recorded instead, and :meth:`create` cancels the job as soon as it is
        created. Managed chat also records a marker before the turn is persisted,
        even when its model job has already reached a terminal state.
        """
        if not session_id or generation_id is None:
            return False
        jobs = self.session.scalars(
            select(InferenceJob).where(InferenceJob.trace_id == generation_id)
        ).all()
        matching = [
            job
            for job in jobs
            if (job.request_payload or {}).get("session_id") == session_id
        ]
        cancelled = False
        for job in matching:
            if job.status in {InferenceJobStatus.QUEUED.value, InferenceJobStatus.CLAIMED.value}:
                self.cancel(job.id)
                cancelled = True
        if not matching or mark_pending:
            timestamp = datetime.now(UTC)
            existing = self.session.get(GenerationCancellation, generation_id)
            if existing is None:
                self.session.add(
                    GenerationCancellation(
                        generation_id=generation_id,
                        session_id=session_id,
                        cancelled_at=timestamp,
                        expires_at=timestamp + timedelta(seconds=self.ttl_seconds),
                    )
                )
                cancelled = True
            elif existing.session_id == session_id:
                existing.cancelled_at = timestamp
                existing.expires_at = timestamp + timedelta(seconds=self.ttl_seconds)
                cancelled = True
            # A marker owned by another session is never overwritten.
        if cancelled:
            self.session.commit()
        return cancelled

    def expire_due(
        self, now: datetime | None = None, *, job_id: UUID | None = None, worker_id: str | None = None,
        exclude_exact_only: bool = False, only_exact_only: bool = False,
    ) -> int:
        timestamp = now or datetime.now(UTC)
        query = select(InferenceJob).where(
            ((InferenceJob.status == InferenceJobStatus.QUEUED.value) & (InferenceJob.expires_at <= timestamp))
            | ((InferenceJob.status == InferenceJobStatus.CLAIMED.value) & (InferenceJob.lease_expires_at <= timestamp))
        )
        if job_id is not None:
            query = query.where(InferenceJob.id == job_id)
        if worker_id is not None:
            query = query.where(InferenceJob.target_worker_id == worker_id)
        if exclude_exact_only:
            query = query.where(InferenceJob.job_type != EXACT_ONLY_JOB_TYPE)
        if only_exact_only:
            query = query.where(InferenceJob.job_type == EXACT_ONLY_JOB_TYPE)
        if self.session.bind is not None and self.session.bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
        jobs = self.session.scalars(query).all()
        for job in jobs:
            job.status = InferenceJobStatus.EXPIRED.value
            job.error_code = InferenceErrorCode.JOB_EXPIRED.value
            job.error_message = "Inference job lease or TTL expired"
            job.failed_at = timestamp
            execution = self._r12c13_execution(job)
            if execution is not None:
                self._finish_r12c13_trace(job, execution)
        self.session.flush()
        return len(jobs)

    def _lock_job(self, job_id: UUID) -> InferenceJob | None:
        query = select(InferenceJob).where(InferenceJob.id == job_id).execution_options(populate_existing=True)
        if self.session.bind is not None and self.session.bind.dialect.name == "postgresql":
            query = query.with_for_update()
        return self.session.scalar(query)

    def cleanup(self, older_than: datetime) -> int:
        terminal = {
            InferenceJobStatus.SUCCEEDED.value,
            InferenceJobStatus.FAILED.value,
            InferenceJobStatus.EXPIRED.value,
            InferenceJobStatus.CANCELLED.value,
        }
        jobs = self.session.scalars(
            select(InferenceJob).where(
                InferenceJob.status.in_(terminal),
                func.coalesce(InferenceJob.completed_at, InferenceJob.failed_at, InferenceJob.updated_at) < older_than,
                ~exists().where(R12C13RequestExecution.job_id == InferenceJob.id),
            )
        ).all()
        for job in jobs:
            self.session.delete(job)
        stale_markers = self.session.scalars(
            select(GenerationCancellation).where(GenerationCancellation.expires_at < older_than)
        ).all()
        for marker in stale_markers:
            self.session.delete(marker)
        self.session.flush()
        return len(jobs)

    def _r12c13_execution(self, job: InferenceJob) -> R12C13RequestExecution | None:
        if job.job_type != EXACT_ONLY_JOB_TYPE:
            return None
        return self.session.scalar(select(R12C13RequestExecution).where(R12C13RequestExecution.job_id == job.id))

    def _finish_r12c13_trace(
        self, job: InferenceJob, execution: R12C13RequestExecution, response: AgentResponse | None = None,
    ) -> None:
        if execution.request_id != job.request_id or execution.trace_id != job.trace_id:
            raise RuntimeError("Request execution identifiers are inconsistent")
        trace = self.session.get(InteractionTrace, execution.trace_id)
        if trace is None:
            raise RuntimeError("Request execution trace is missing")
        payload = dict(trace.payload)
        payload["status"] = job.status
        payload["error_code"] = job.error_code
        if response is not None:
            session_id = payload.get("session_id")
            if not isinstance(session_id, str):
                raise RuntimeError("Request execution session is missing")
            payload["response"] = response.model_dump(mode="json")
            self.session.add(Message(session_id=session_id, role="assistant", content=response.speech, trace_id=job.trace_id))
        trace.payload = payload

    def _valid_claim(self, job_id: UUID, worker_id: str, token: str, now: datetime | None) -> InferenceJob:
        timestamp = now or datetime.now(UTC)
        self.expire_due(
            timestamp,
            job_id=job_id if self.scope_claim_validation_expiry else None,
            worker_id=worker_id if self.scope_claim_validation_expiry else None,
        )
        job = self.session.get(InferenceJob, job_id)
        if job is None:
            raise InferenceJobNotFoundError(job_id)
        if (
            job.status != InferenceJobStatus.CLAIMED.value
            or job.claimed_by_worker_id != worker_id
            or job.claim_token is None
            or not self._claim_token_matches(job.claim_token, token)
            or job.lease_expires_at is None
            or self._as_utc(job.lease_expires_at) <= timestamp
        ):
            raise InferenceJobLeaseError(job_id)
        return job

    @staticmethod
    def _claim_token_matches(stored: str, supplied: str) -> bool:
        if stored.startswith(CLAIM_DIGEST_PREFIX):
            return secrets.compare_digest(stored, CLAIM_DIGEST_PREFIX + hash_auth_token(supplied))
        return secrets.compare_digest(stored.encode("utf-8"), supplied.encode("utf-8"))

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value

    @staticmethod
    def _to_info(job: InferenceJob) -> InferenceJobInfo:
        return InferenceJobInfo(
            id=job.id,
            request_id=job.request_id,
            trace_id=job.trace_id,
            status=InferenceJobStatus(job.status),
            target_worker_id=job.target_worker_id,
            model_alias=job.model_alias,
            model_version_requirement=job.model_version_requirement,
            claimed_by_worker_id=job.claimed_by_worker_id,
            result=InferenceJobResult.model_validate(job.result_payload) if job.result_payload else None,
            error_code=InferenceErrorCode(job.error_code) if job.error_code else None,
            error_message=job.error_message,
            created_at=job.created_at,
            queued_at=job.queued_at,
            claimed_at=job.claimed_at,
            completed_at=job.completed_at,
            failed_at=job.failed_at,
            expires_at=job.expires_at,
            lease_expires_at=job.lease_expires_at,
        )