import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.persistence.models import AuthSession, DialogueDebugAuditEvent, DialogueDebugSession, SessionRecord, User


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_URL_ENV = "POSTGRES_INTEGRATION_URL"


@pytest.fixture
def postgres_session() -> Session:
    postgres_url = os.environ.get(INTEGRATION_URL_ENV)
    if not postgres_url:
        pytest.skip(f"set {INTEGRATION_URL_ENV} to run PostgreSQL dialogue debug integration tests")
    if not postgres_url.startswith("postgresql+") or "test" not in postgres_url.lower():
        pytest.fail(f"{INTEGRATION_URL_ENV} must target a dedicated PostgreSQL test database")

    environment = os.environ | {"APP_ENV": "test", "DATABASE_URL": postgres_url}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=PROJECT_ROOT, env=environment, check=True)
    engine = create_engine(postgres_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    with session_factory() as session:
        yield session
    engine.dispose()


def test_postgres_debug_session_endpoint_persists_session_record_before_fk(postgres_session: Session, monkeypatch) -> None:
    test_suffix = uuid4().hex
    username = f"postgres-debug-{test_suffix}"
    debug_session_id: str | None = None

    def override_session():
        yield postgres_session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("postgres-test-service-token"))
    app.dependency_overrides = {
        dependencies.get_session: override_session,
        get_provider_router: lambda: None,
        get_knowledge_service: lambda: None,
    }
    try:
        with TestClient(app) as client:
            token = client.post("/auth/dev-login", json={"username": username, "admin": True}).json()["access_token"]
            response = client.post(
                "/admin/dialogue-lab/debug-sessions",
                json={"scope": "postgres-fk-regression"},
                headers={"Authorization": f"Bearer {token}"},
            )

        assert response.status_code == 201
        debug_session_id = response.json()["session_id"]
        debug = postgres_session.scalar(
            select(DialogueDebugSession).where(DialogueDebugSession.session_id == debug_session_id)
        )
        assert debug is not None
        assert postgres_session.get(SessionRecord, debug.session_id) is not None
    finally:
        if debug_session_id is not None:
            postgres_session.execute(
                delete(DialogueDebugAuditEvent).where(DialogueDebugAuditEvent.session_id == debug_session_id)
            )
            postgres_session.execute(
                delete(DialogueDebugSession).where(DialogueDebugSession.session_id == debug_session_id)
            )
            postgres_session.execute(delete(SessionRecord).where(SessionRecord.id == debug_session_id))
        user = postgres_session.scalar(select(User).where(User.username == username))
        if user is not None:
            postgres_session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
            postgres_session.delete(user)
        postgres_session.commit()
        app.dependency_overrides.clear()