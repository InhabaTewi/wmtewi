import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from packages.auth import hash_auth_token
from packages.persistence.config import settings
from packages.persistence.models import WorkerNode, WorkerTelemetrySample
from packages.schemas.worker import (
    WorkerHeartbeatRequest,
    WorkerInfo,
    WorkerRegisterRequest,
    WorkerStatus,
    effective_worker_status,
)
from packages.worker_nodes.repository import WorkerNodeRepository


class WorkerNotFoundError(Exception):
    pass


TELEMETRY_RETENTION = timedelta(days=7)
TELEMETRY_SAMPLE_INTERVAL = timedelta(minutes=1)


class WorkerRegistryService:
    def __init__(self, session: Session, heartbeat_timeout_seconds: int | None = None) -> None:
        self.session = session
        self.repository = WorkerNodeRepository(session)
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds or settings.worker_heartbeat_timeout_seconds

    def register(self, request: WorkerRegisterRequest, now: datetime | None = None) -> WorkerInfo:
        timestamp = now or datetime.now(UTC)
        worker = self.repository.get(request.worker_id)
        if worker is None:
            worker = WorkerNode(worker_id=request.worker_id, node_name=request.worker_id)
            self.repository.add(worker)
        self._apply_metadata(worker, request, timestamp)
        self.session.flush()
        return self._to_info(worker, timestamp)

    def heartbeat(self, worker_id: str, request: WorkerHeartbeatRequest, now: datetime | None = None) -> WorkerInfo:
        if settings.worker_telemetry_history_enabled:
            worker = self.session.scalar(select(WorkerNode).where(WorkerNode.worker_id == worker_id).with_for_update())
        else:
            worker = self.repository.get(worker_id)
        if worker is None:
            raise WorkerNotFoundError(worker_id)
        timestamp = now or datetime.now(UTC)
        self._apply_metadata(worker, request, timestamp)
        if settings.worker_telemetry_history_enabled:
            self._record_telemetry(worker, timestamp)
        self.session.flush()
        return self._to_info(worker, timestamp)

    def _record_telemetry(self, worker: WorkerNode, timestamp: datetime) -> None:
        timestamp = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=UTC)
        latest = self.session.scalar(
            select(WorkerTelemetrySample.observed_at)
            .where(WorkerTelemetrySample.worker_id == worker.worker_id)
            .order_by(WorkerTelemetrySample.observed_at.desc())
            .limit(1)
        )
        if latest is not None:
            latest = latest if latest.tzinfo else latest.replace(tzinfo=UTC)
            if timestamp - latest < TELEMETRY_SAMPLE_INTERVAL:
                return
        self.session.execute(delete(WorkerTelemetrySample).where(WorkerTelemetrySample.observed_at < timestamp - TELEMETRY_RETENTION))
        self.session.add(WorkerTelemetrySample(
            worker_id=worker.worker_id, observed_at=timestamp, status=worker.status,
            gpu_utilization_percent=worker.gpu_utilization_percent, gpu_temperature_c=worker.gpu_temperature_c,
            vram_used_mb=worker.vram_used_mb, vram_total_mb=worker.vram_total_mb,
            current_task_id=worker.current_task_id,
            capabilities=worker.capabilities, capability_statuses=worker.capability_statuses,
        ))

    def get(self, worker_id: str, now: datetime | None = None) -> WorkerInfo:
        worker = self.repository.get(worker_id)
        if worker is None:
            raise WorkerNotFoundError(worker_id)
        return self._to_info(worker, now or datetime.now(UTC))

    def issue_worker_token(self, worker_id: str) -> str:
        """Rotate a per-worker credential for ``worker_id`` and return the token.

        Only the SHA-256 hash is persisted, so a database leak does not expose
        the credential. The worker proves its identity by presenting this token
        instead of the shared service token.
        """
        worker = self.repository.get(worker_id)
        if worker is None:
            raise WorkerNotFoundError(worker_id)
        token = secrets.token_urlsafe(32)
        worker.worker_token_hash = hash_auth_token(token)
        self.session.flush()
        return token

    def authenticate_worker_token(self, token: str | None) -> str | None:
        """Return the ``worker_id`` bound to ``token``, or ``None`` if unknown."""
        if not token:
            return None
        worker = self.repository.get_by_token_hash(hash_auth_token(token))
        return worker.worker_id if worker is not None else None

    def verify_worker_token(self, worker_id: str, token: str | None) -> bool:
        """Return True when ``token`` is the credential bound to ``worker_id``."""
        if not token:
            return False
        worker = self.repository.get(worker_id)
        if worker is None or worker.worker_token_hash is None:
            return False
        return worker.worker_token_hash == hash_auth_token(token)

    def list(self, now: datetime | None = None) -> list[WorkerInfo]:
        timestamp = now or datetime.now(UTC)
        return [self._to_info(worker, timestamp) for worker in self.repository.list()]

    @staticmethod
    def _apply_metadata(worker: WorkerNode, request: WorkerRegisterRequest | WorkerHeartbeatRequest, timestamp: datetime) -> None:
        worker.status = request.status.value
        worker.capabilities = [capability.value for capability in request.capabilities]
        worker.capability_statuses = {
            capability.value: status.value for capability, status in request.capability_statuses.items()
        }
        worker.gpu_name = request.gpu_name
        worker.gpu_count = request.gpu_count
        worker.vram_total_mb = request.vram_total_mb
        worker.vram_used_mb = request.vram_used_mb
        worker.vram_free_mb = request.vram_free_mb
        worker.gpu_utilization_percent = request.gpu_utilization_percent
        worker.gpu_temperature_c = request.gpu_temperature_c
        worker.loaded_model = request.loaded_model
        worker.model_version = request.model_version
        worker.model_alias = request.model_alias
        worker.current_task_id = request.current_task_id
        worker.service_version = request.service_version
        worker.last_error_category = (
            request.last_error_category.value if request.last_error_category is not None else None
        )
        worker.last_heartbeat_at = timestamp
        worker.last_seen_at = timestamp

    def _to_info(self, worker: WorkerNode, now: datetime) -> WorkerInfo:
        reported_status = WorkerStatus(worker.status)
        effective_status = effective_worker_status(
            reported_status, worker.last_heartbeat_at, now, self.heartbeat_timeout_seconds,
        )
        return WorkerInfo(
            id=worker.id,
            worker_id=worker.worker_id,
            enabled=worker.enabled,
            status=reported_status,
            effective_status=effective_status,
            capabilities=worker.capabilities or [],
            capability_statuses=worker.capability_statuses or {},
            gpu_name=worker.gpu_name,
            gpu_count=worker.gpu_count,
            vram_total_mb=worker.vram_total_mb,
            vram_used_mb=worker.vram_used_mb,
            vram_free_mb=worker.vram_free_mb,
            gpu_utilization_percent=worker.gpu_utilization_percent,
            gpu_temperature_c=worker.gpu_temperature_c,
            loaded_model=worker.loaded_model,
            model_version=worker.model_version,
            model_alias=worker.model_alias,
            current_task_id=worker.current_task_id,
            service_version=worker.service_version,
            last_error_category=worker.last_error_category,
            last_heartbeat_at=worker.last_heartbeat_at,
            last_seen_at=worker.last_seen_at,
            created_at=worker.created_at,
            updated_at=worker.updated_at,
        )