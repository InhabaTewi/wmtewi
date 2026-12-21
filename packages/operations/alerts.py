from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from packages.persistence.models import AdminOperationAuditEvent, OperationsAlert, OperationsAlertEvent, User
from packages.schemas.admin import AdminProviderDiagnosticRead


class AlertNotFoundError(Exception):
    pass


class AlertService:
    def __init__(self, session: Session):
        self.session = session

    def _lock_provider_diagnostics(self) -> None:
        dialect = self.session.get_bind().dialect.name
        if dialect == "postgresql":
            # Serialize starts and completions across API processes, even before an alert exists.
            self.session.execute(select(func.pg_advisory_xact_lock(5931323301496963653)))
        elif dialect != "sqlite":
            raise RuntimeError("Unsupported database dialect for Provider diagnostics")

    def begin_provider_diagnostic(self, actor: User) -> UUID:
        self._lock_provider_diagnostics()
        event = AdminOperationAuditEvent(
            actor_user_id=actor.id, action="provider.diagnostic", target="cloud", result="accepted",
            confirmation_matched=False, redacted_summary="Cloud provider diagnostic requested",
            metadata_={}, created_at=datetime.now(UTC),
        )
        self.session.add(event)
        self.session.flush()
        previous = self.session.scalar(
            select(func.max(AdminOperationAuditEvent.created_at)).where(
                AdminOperationAuditEvent.action == "provider.diagnostic", AdminOperationAuditEvent.id != event.id,
            )
        )
        if previous is not None:
            if previous.tzinfo is None:
                previous = previous.replace(tzinfo=UTC)
            if previous >= event.created_at:
                event.created_at = previous + timedelta(microseconds=1)
        return event.id

    def complete_provider_diagnostic(
        self, event_id: UUID, observation: AdminProviderDiagnosticRead, actor: User,
    ) -> None:
        self._lock_provider_diagnostics()
        result = self.session.execute(
            update(AdminOperationAuditEvent)
            .where(
                AdminOperationAuditEvent.id == event_id, AdminOperationAuditEvent.action == "provider.diagnostic",
                AdminOperationAuditEvent.result == "accepted",
            )
            .values(
                result={"healthy": "success", "degraded": "degraded", "unavailable": "unavailable", "unknown": "unavailable"}[observation.state],
                error_code=observation.category,
                redacted_summary="Cloud provider diagnostic completed",
            )
        )
        if result.rowcount != 1:
            raise ValueError("Provider diagnostic audit event not found")
        event = self.session.get(AdminOperationAuditEvent, event_id)
        if event is None:
            raise ValueError("Provider diagnostic audit event not found")
        newer = self.session.scalar(
            select(AdminOperationAuditEvent.id).where(
                AdminOperationAuditEvent.action == "provider.diagnostic",
                AdminOperationAuditEvent.created_at > event.created_at,
                or_(
                    AdminOperationAuditEvent.result == "success",
                    and_(AdminOperationAuditEvent.result == "unavailable", AdminOperationAuditEvent.error_code.is_not(None)),
                ),
            ).limit(1)
        )
        if newer is None:
            observed_at = event.created_at
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=UTC)
            self.observe_provider(observation, actor, observed_at=observed_at)

    def observe_provider(
        self, observation: AdminProviderDiagnosticRead, actor: User, *, observed_at: datetime | None = None,
    ) -> None:
        if observation.state in {"degraded", "unknown"}:
            return
        if observation.state == "unavailable" and observation.category is None:
            raise ValueError("Unavailable provider observation requires a category")
        self._observe(
            "cloud_provider_probe", observation.state == "unavailable",
            observation.category, actor, observed_at or datetime.now(UTC),
        )

    def observe_worker(self, worker_id: UUID, offline: bool, observed_at: datetime) -> None:
        if observed_at.utcoffset() is None:
            raise ValueError("Worker observation time must include a timezone")
        self._observe(f"worker_offline:{worker_id}", offline, "worker_offline", None, observed_at)

    def _observe(
        self, key: str, failed: bool, category: str | None, actor: User | None, now: datetime,
    ) -> None:
        if not failed:
            alert = self.session.scalar(
                select(OperationsAlert).where(OperationsAlert.alert_key == key).with_for_update()
            )
            if alert is not None and alert.state == "active":
                result = self.session.execute(
                    update(OperationsAlert).where(
                        OperationsAlert.id == alert.id,
                        OperationsAlert.state == "active",
                        OperationsAlert.last_seen_at <= now,
                    ).values(state="resolved", resolved_at=now).execution_options(synchronize_session=False)
                )
                if result.rowcount == 1:
                    self.session.refresh(alert)
                    self._event(alert, "resolved", actor)
            return

        if category is None:
            raise ValueError("Failure observation requires a category")
        dialect = self.session.get_bind().dialect.name
        if dialect == "postgresql":
            insert = pg_insert
        elif dialect == "sqlite":
            insert = sqlite_insert
        else:
            raise RuntimeError("Unsupported database dialect for alert deduplication")
        self.session.execute(
            insert(OperationsAlert).values(
                id=uuid4(), alert_key=key, state="active", category=category,
                occurrences=0, first_seen_at=now, last_seen_at=now,
            ).on_conflict_do_nothing(index_elements=["alert_key"])
        )
        alert = self.session.scalar(
            select(OperationsAlert).where(OperationsAlert.alert_key == key).with_for_update()
        )
        if alert is None:
            raise RuntimeError("Alert could not be loaded after insertion")
        latest = alert.resolved_at if alert.state == "resolved" and alert.resolved_at else alert.last_seen_at
        if latest.tzinfo is None:
            latest = latest.replace(tzinfo=UTC)
        if alert.occurrences and now <= latest:
            alert.occurrences += 1
            return
        if alert.occurrences == 0 or alert.state == "resolved":
            alert.state = "active"
            alert.category = category
            alert.first_seen_at = now
            alert.resolved_at = None
            alert.acknowledged_at = None
            alert.acknowledged_by_user_id = None
            self._event(alert, "triggered", actor)
        elif alert.category != category:
            alert.category = category
            alert.acknowledged_at = None
            alert.acknowledged_by_user_id = None
            self._event(alert, "changed", actor)
        alert.occurrences += 1
        alert.last_seen_at = now

    def acknowledge(self, alert_id: UUID, actor: User) -> OperationsAlert:
        result = self.session.execute(
            update(OperationsAlert).where(
                OperationsAlert.id == alert_id,
                OperationsAlert.acknowledged_at.is_(None),
            ).values(acknowledged_at=datetime.now(UTC), acknowledged_by_user_id=actor.id)
        )
        alert = self.session.get(OperationsAlert, alert_id)
        if alert is None:
            raise AlertNotFoundError()
        if result.rowcount == 1:
            self._event(alert, "acknowledged", actor)
            self.session.add(AdminOperationAuditEvent(
                actor_user_id=actor.id, action="ops.alert.acknowledge", target=str(alert.id),
                result="success", confirmation_matched=False,
                redacted_summary="Operations alert acknowledged", metadata_={},
            ))
        return alert

    def _event(self, alert: OperationsAlert, event_type: str, actor: User | None) -> None:
        self.session.add(OperationsAlertEvent(
            alert_id=alert.id, event_type=event_type, category=alert.category, actor_user_id=actor.id if actor else None,
            created_at=datetime.now(UTC),
        ))
