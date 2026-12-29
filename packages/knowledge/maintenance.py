import asyncio
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from packages.persistence.models import GTEMaintenanceGate, GTEMaintenanceRequest
from packages.providers.base import ProviderUnavailableError


gate_table = GTEMaintenanceGate.__table__
request_table = GTEMaintenanceRequest.__table__


class GTEMaintenanceError(ProviderUnavailableError):
    def __init__(self) -> None:
        super().__init__("GTE_MAINTENANCE", diagnostic_code="GTE_MAINTENANCE")


class GTEGateUnavailable(ProviderUnavailableError):
    def __init__(self) -> None:
        super().__init__("GTE_GATE_UNAVAILABLE", diagnostic_code="GTE_GATE_UNAVAILABLE")


class GTEGate:
    def __init__(self, engine: Engine, *, allow_sqlite: bool = False) -> None:
        if engine.dialect.name not in {"postgresql", "sqlite"}:
            raise ValueError("GTE gate requires PostgreSQL or SQLite")
        self.engine = engine
        self.allow_sqlite = allow_sqlite

    @contextmanager
    def _transaction(self):
        if self.engine.dialect.name == "sqlite" and not self.allow_sqlite:
            raise GTEGateUnavailable()
        try:
            with self.engine.connect() as connection:
                if connection.dialect.name == "sqlite":
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                else:
                    connection.begin()
                try:
                    yield connection
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
        except SQLAlchemyError as exc:
            raise GTEGateUnavailable() from exc

    @staticmethod
    def _locked_state(connection: Connection) -> bool:
        enabled = connection.execute(
            select(gate_table.c.enabled).where(gate_table.c.id == 1).with_for_update()
        ).scalar_one_or_none()
        if enabled is None:
            raise GTEGateUnavailable()
        return bool(enabled)

    def enter(self) -> str:
        request_id = str(uuid4())
        with self._transaction() as connection:
            if self._locked_state(connection):
                raise GTEMaintenanceError()
            connection.execute(insert(request_table).values(id=request_id, started_at=datetime.now(UTC)))
        return request_id

    def leave(self, request_id: str) -> None:
        with self._transaction() as connection:
            result = connection.execute(delete(request_table).where(request_table.c.id == request_id))
            if result.rowcount != 1:
                raise GTEGateUnavailable()

    def status(self, *, enabled: bool | None = None) -> dict[str, bool | int]:
        with self._transaction() as connection:
            current = self._locked_state(connection)
            if enabled is not None:
                connection.execute(update(gate_table).where(gate_table.c.id == 1).values(enabled=enabled))
                current = enabled
            active = connection.execute(select(func.count()).select_from(request_table)).scalar_one()
        return {"maintenance": current, "in_flight": active}

    @asynccontextmanager
    async def request(self):
        admission = asyncio.create_task(asyncio.to_thread(self.enter))
        try:
            request_id = await asyncio.shield(admission)
        except asyncio.CancelledError:
            try:
                request_id = await admission
            except (GTEMaintenanceError, GTEGateUnavailable):
                pass
            else:
                await asyncio.to_thread(self.leave, request_id)
            raise
        try:
            yield
        finally:
            await asyncio.to_thread(self.leave, request_id)
