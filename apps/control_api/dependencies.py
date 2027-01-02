import asyncio
import hashlib
import hmac
import secrets
from collections.abc import AsyncGenerator, Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from packages.auth import hash_auth_token
from packages.channels.outbound import (
    NapCatHttpQQOutboundSender,
    NoopQQOutboundSender,
    QQOutboundSender,
    UnavailableQQOutboundSender,
)
from packages.persistence.config import settings
from packages.persistence.models import AuthSession, User
from packages.knowledge.embedding import ExternalOpenAIEmbeddingProvider
from packages.knowledge.maintenance import GTEGate
from packages.knowledge.service import KnowledgeService
from packages.operations import OperationsService, SafeOperationsRunner
from packages.qq_login import HttpQQLoginBroker, QQLoginService, SafeQQLoginBroker
from packages.runtime_composition import graph_memory_store, operations_runner, qq_login_broker
from packages.persona.repository import PersonaRepository
from packages.providers import ExternalOpenAIProvider, FailoverPolicy, LocalWorkerProvider, ProviderRouter
from packages.providers.local_cloud_fallback import PreferLocalWithCloudFallbackProvider
from packages.providers.pool_chat import PoolProvider
from packages.schemas.worker import WorkerCapability, WorkerStatus
from packages.worker_nodes.service import WorkerRegistryService


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ReadinessState = Literal["healthy", "degraded", "unavailable", "not_configured"]


def database_engine_options(database_url: str) -> dict:
    if database_url.startswith("sqlite"):
        return {}
    return {
        "pool_pre_ping": True,
        "pool_size": settings.database_pool_size,
        "max_overflow": settings.database_max_overflow,
        "pool_recycle": settings.database_pool_recycle,
        "connect_args": {"connect_timeout": settings.database_connect_timeout},
    }


def create_database_engine(database_url: str | None = None):
    url = database_url or settings.database_url
    if url.startswith("sqlite"):
        return create_engine(url)
    return create_engine(url, **database_engine_options(url))


engine = create_database_engine()
gate_engine = create_database_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def is_valid_service_authorization(authorization: str | None) -> bool:
    expected = settings.service_token.get_secret_value() if settings.service_token is not None else None
    if not expected or authorization is None:
        return False
    scheme, separator, provided = authorization.partition(" ")
    return separator == " " and scheme == "Bearer" and bool(provided) and secrets.compare_digest(provided, expected)


def is_valid_worker_authorization(authorization: str | None) -> bool:
    if settings.worker_service_token_file is None:
        return is_valid_service_authorization(authorization)
    if authorization is None:
        return False
    try:
        with settings.worker_service_token_file.open(encoding="ascii") as token_file:
            raw = token_file.read(4097)
    except (OSError, UnicodeError):
        return False
    if len(raw) > 4096:
        return False
    expected = raw.strip()
    if not 16 <= len(expected) <= 4096 or any(character in expected for character in ("\n", "\r", "\x00")):
        return False
    scheme, separator, provided = authorization.partition(" ")
    return (
        separator == " "
        and scheme == "Bearer"
        and bool(provided)
        and secrets.compare_digest(provided.encode("utf-8"), expected.encode("ascii"))
    )


def is_valid_worker_request(authorization: str | None) -> bool:
    """Worker-route auth: shared service token OR a bound per-worker token."""
    if is_valid_worker_authorization(authorization):
        return True
    token = _bearer_token(authorization)
    if token is None:
        return False
    with SessionLocal() as session:
        return WorkerRegistryService(session).authenticate_worker_token(token) is not None


def resolve_bound_worker_id(authorization: str | None, session: Session) -> str | None:
    """Resolve the caller's worker identity from a bearer credential.

    Returns the ``worker_id`` when the caller presented a valid per-worker token,
    or ``None`` when the caller presented the shared service token (no bound
    identity). Raises ``HTTPException(401)`` when the credential is invalid.
    """
    token = _bearer_token(authorization)
    if token is None:
        raise _user_authentication_error()
    worker_id = WorkerRegistryService(session).authenticate_worker_token(token)
    if worker_id is not None:
        return worker_id
    if is_valid_worker_authorization(authorization):
        return None
    raise _user_authentication_error()


def require_qq_channel_authorization(authorization: str | None = Header(default=None)) -> None:
    expected = settings.qq_channel_token.get_secret_value() if settings.qq_channel_token is not None else None
    service_token = settings.service_token.get_secret_value() if settings.service_token is not None else None
    scheme, separator, provided = authorization.partition(" ") if authorization is not None else ("", "", "")
    if (
        not expected
        or expected == service_token
        or scheme != "Bearer"
        or separator != " "
        or not provided
        or not secrets.compare_digest(provided, expected)
    ):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )


_NAPCAT_SIGNATURE_PREFIX = "sha1="


async def require_qq_onebot_event_authorization(
    request: Request,
    authorization: str | None = Header(default=None),
    x_signature: str | None = Header(default=None),
) -> None:
    """Accept either the Bearer channel token or NapCat's httpClient signature.

    NapCat 4.x http callbacks carry ``X-Signature: sha1=<HMAC-SHA1(token, body)>``
    instead of an Authorization header; both forms are bound to the same secret.
    """
    if authorization is not None or x_signature is None:
        require_qq_channel_authorization(authorization)
        return
    expected = settings.qq_channel_token.get_secret_value() if settings.qq_channel_token is not None else None
    service_token = settings.service_token.get_secret_value() if settings.service_token is not None else None
    body = await request.body()
    digest = x_signature[len(_NAPCAT_SIGNATURE_PREFIX):] if x_signature.startswith(_NAPCAT_SIGNATURE_PREFIX) else ""
    if (
        not expected
        or expected == service_token
        or not body
        or len(digest) != 40
        or not secrets.compare_digest(
            digest.lower(), hmac.new(expected.encode(), body, hashlib.sha1).hexdigest()
        )
    ):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})


async def get_qq_outbound_sender() -> AsyncGenerator[QQOutboundSender, None]:
    if not settings.qq_outbound_enabled:
        yield NoopQQOutboundSender()
        return
    if settings.qq_napcat_api_base_url is None or settings.qq_napcat_access_token is None:
        yield UnavailableQQOutboundSender()
        return
    sender = NapCatHttpQQOutboundSender(
        base_url=settings.qq_napcat_api_base_url,
        access_token=settings.qq_napcat_access_token,
        timeout_seconds=settings.qq_napcat_timeout_seconds,
    )
    try:
        yield sender
    finally:
        await sender.aclose()


def _user_authentication_error() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Unauthorized",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, separator, token = authorization.partition(" ")
    return token if separator == " " and scheme == "Bearer" and token else None


def get_optional_current_user(
    authorization: str | None = Header(default=None), session: Session = Depends(get_session)
) -> User | None:
    token = _bearer_token(authorization)
    if token is None:
        if authorization is None:
            return None
        raise _user_authentication_error()
    auth_session = session.scalar(select(AuthSession).where(AuthSession.token_hash == hash_auth_token(token)))
    if auth_session is None or auth_session.revoked_at is not None:
        raise _user_authentication_error()
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise _user_authentication_error()
    user = session.get(User, auth_session.user_id)
    if user is None or not user.is_active:
        raise _user_authentication_error()
    auth_session.last_used_at = datetime.now(UTC)
    session.commit()
    return user


def require_current_user(
    current_user: User | None = Depends(get_optional_current_user),
) -> User:
    if current_user is None:
        raise _user_authentication_error()
    return current_user


def require_current_admin_user(current_user: User = Depends(require_current_user)) -> User:
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return current_user


def require_worker_observer(current_user: User = Depends(require_current_user)) -> User:
    if current_user.is_admin:
        return current_user
    if (
        settings.app_env == "test"
        and current_user.role == "viewer"
        and str(current_user.id) in settings.isolated_worker_observer_user_ids
    ):
        return current_user
    raise HTTPException(status_code=403, detail="Worker observation access required")


def get_current_auth_session(
    authorization: str | None = Header(default=None), session: Session = Depends(get_session)
) -> AuthSession:
    token = _bearer_token(authorization)
    if token is None:
        raise _user_authentication_error()
    auth_session = session.scalar(select(AuthSession).where(AuthSession.token_hash == hash_auth_token(token)))
    if auth_session is None or auth_session.revoked_at is not None:
        raise _user_authentication_error()
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise _user_authentication_error()
    return auth_session


def create_provider_router() -> ProviderRouter:
    if settings.llm_provider_mode == "local_worker":
        local = LocalWorkerProvider(
            SessionLocal,
            claim_timeout_seconds=settings.local_job_claim_timeout_seconds,
            inference_timeout_seconds=settings.local_inference_timeout_seconds,
            lease_seconds=settings.local_worker_job_lease_seconds,
            ttl_seconds=settings.local_worker_job_ttl_seconds,
            result_poll_interval_seconds=settings.local_worker_result_poll_interval_seconds,
            exact_test_worker_id=settings.r12c10_exact_worker_id,
        )
        return ProviderRouter(external=None, local=local, mode="local_worker")

    external = ExternalOpenAIProvider(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model_id=settings.llm_model,
            connect_timeout=settings.llm_connect_timeout,
            read_timeout=settings.llm_read_timeout,
            max_retries=settings.llm_max_retries,
        )
    if settings.llm_provider_mode == "prefer_local_with_cloud_fallback":
        local = LocalWorkerProvider(
            SessionLocal,
            claim_timeout_seconds=settings.local_job_claim_timeout_seconds,
            inference_timeout_seconds=settings.local_inference_timeout_seconds,
            lease_seconds=settings.local_worker_job_lease_seconds,
            ttl_seconds=settings.local_worker_job_ttl_seconds,
            result_poll_interval_seconds=settings.local_worker_result_poll_interval_seconds,
        )
        return ProviderRouter(external=external, local=local, mode="prefer_local_with_cloud_fallback")
    return ProviderRouter(external=external, mode="cloud")


async def get_provider_router() -> AsyncGenerator[ProviderRouter, None]:
    router = create_provider_router()
    try:
        yield router
    finally:
        if router.external is not None:
            await router.external.aclose()
        if router.local is not None:
            await router.local.aclose()


def create_knowledge_service(session: Session) -> KnowledgeService:
    return KnowledgeService(
        session,
        ExternalOpenAIEmbeddingProvider(
            base_url=settings.embedding_base_url,
            api_key=settings.embedding_api_key,
            model_id=settings.embedding_model,
            dimension=settings.embedding_dimension,
            connect_timeout=settings.embedding_connect_timeout,
            read_timeout=settings.embedding_read_timeout,
            max_retries=settings.embedding_max_retries,
            gate=GTEGate(gate_engine) if settings.embedding_model == KnowledgeService.GTE_INSTRUCT_MODEL else None,
            unix_socket=settings.embedding_unix_socket,
        ),
    )


async def get_knowledge_service(
    session: Session = Depends(get_session),
) -> AsyncGenerator[KnowledgeService, None]:
    knowledge = create_knowledge_service(session)
    try:
        yield knowledge
    finally:
        await knowledge.embedding_provider.aclose()


def personal_gte_available(knowledge: KnowledgeService) -> bool:
    return settings.personal_gte_enabled and knowledge.embedding_provider.model_id == KnowledgeService.GTE_INSTRUCT_MODEL


def get_operations_service(session: Session = Depends(get_session)) -> OperationsService:
    return OperationsService(session, operations_runner())


def get_qq_login_service(session: Session = Depends(get_session)) -> QQLoginService:
    broker = qq_login_broker()
    if isinstance(broker, SafeQQLoginBroker) and settings.qq_broker_enabled:
        broker = HttpQQLoginBroker(settings)
    return QQLoginService(session, broker)


def _expected_alembic_revision() -> str:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    return ScriptDirectory.from_config(config).get_current_head()


def check_database_readiness() -> bool:
    try:
        with engine.connect() as connection:
            if connection.scalar(text("SELECT 1")) != 1:
                return False
            if connection.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")) != 1:
                return False
            return connection.scalar(text("SELECT version_num FROM alembic_version")) == _expected_alembic_revision()
    except Exception:
        return False


def check_persona_readiness() -> bool:
    try:
        with SessionLocal() as session:
            return PersonaRepository(session).get_active("inaba") is not None
    except Exception:
        return False


def check_graph_memory_readiness() -> ReadinessState:
    if settings.graph_memory_backend != "neo4j":
        return "not_configured"
    store = graph_memory_store()
    try:
        return "healthy" if (store is not None and store.ping()) else "unavailable"
    except Exception:
        return "unavailable"


async def check_llm_readiness() -> ReadinessState:
    router = create_provider_router()
    try:
        if router.mode == "prefer_local_with_cloud_fallback":
            if router.local is None or router.external is None:
                return "unavailable"
            return (await PreferLocalWithCloudFallbackProvider(router.local, router.external, FailoverPolicy()).health_status()).state
        provider = router.local if router.mode == "local_worker" else router.external
        if isinstance(provider, ExternalOpenAIProvider):
            return (await provider.health_status()).state
        return "healthy" if provider is not None and await provider.health() else "unavailable"
    except Exception:
        return "unavailable"
    finally:
        if router.external is not None:
            await router.external.aclose()
        if router.local is not None:
            await router.local.aclose()


async def check_external_llm_readiness() -> ReadinessState:
    """External/cloud model provider availability (EXTERNAL_ONLY / HYBRID_AGENT external leg).

    Reported independently of ``check_llm_readiness`` (the provider router used by the
    admin projection). A missing external configuration is ``not_configured``, not
    ``unavailable``, so LOCAL_ONLY mode is never degraded by an absent cloud provider.
    """
    if settings.llm_base_url is None:
        return "not_configured"
    provider = ExternalOpenAIProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model_id=settings.llm_model,
        connect_timeout=settings.llm_connect_timeout,
        read_timeout=settings.llm_read_timeout,
        max_retries=settings.llm_max_retries,
    )
    try:
        return (await provider.health_status()).state
    except Exception:
        return "unavailable"
    finally:
        await provider.aclose()


def check_worker_pool_readiness() -> ReadinessState:
    """Worker pool liveness: at least one ONLINE worker with a fresh heartbeat."""
    try:
        with SessionLocal() as session:
            workers = WorkerRegistryService(session).list()
    except Exception:
        return "unavailable"
    if any(worker.effective_status in {WorkerStatus.ONLINE, WorkerStatus.BUSY} for worker in workers):
        return "healthy"
    return "unavailable"


async def check_local_llm_readiness() -> ReadinessState:
    """Local GPU pool LLM inference capability (the LOCAL_ONLY / HYBRID_AGENT local chat source)."""
    if not settings.web_pool_worker_id:
        return "not_configured"
    provider = PoolProvider(SessionLocal, settings.web_pool_worker_id, WorkerCapability.LLM_INFERENCE)
    try:
        return "healthy" if await provider.health() else "unavailable"
    except Exception:
        return "unavailable"
    finally:
        await provider.aclose()


async def check_tts_readiness() -> ReadinessState:
    """Local GPU pool TTS (voice) capability."""
    if not settings.web_pool_worker_id:
        return "not_configured"
    provider = PoolProvider(SessionLocal, settings.web_pool_worker_id, WorkerCapability.TTS)
    try:
        return "healthy" if await provider.health() else "unavailable"
    except Exception:
        return "unavailable"
    finally:
        await provider.aclose()


async def check_embedding_readiness() -> ReadinessState:
    if settings.embedding_base_url is None and settings.embedding_unix_socket is None:
        return "not_configured"
    knowledge = create_knowledge_service(SessionLocal())
    try:
        return (await knowledge.embedding_provider.health_status()).state
    except Exception:
        return "unavailable"
    finally:
        knowledge.session.close()
        await knowledge.embedding_provider.aclose()


def _capability_state(state: str) -> str:
    """Normalize a provider health state (``healthy``) to a report capability state (``ok``)."""
    return "ok" if state == "healthy" else state


def _is_serving(state: str) -> bool:
    """A capability is serving when it is fully or partially available (not down/unconfigured)."""
    return state in {"ok", "degraded"}


async def readiness_report() -> dict[str, str]:
    try:
        results = await asyncio.wait_for(
            asyncio.gather(
                asyncio.to_thread(check_database_readiness),
                asyncio.to_thread(check_persona_readiness),
                check_external_llm_readiness(),
                check_local_llm_readiness(),
                check_embedding_readiness(),
                asyncio.to_thread(check_worker_pool_readiness),
                check_tts_readiness(),
                asyncio.to_thread(check_graph_memory_readiness),
            ),
            timeout=settings.readiness_timeout,
        )
    except (asyncio.TimeoutError, Exception):
        return {
            "status": "not_ready",
            "database": "unavailable",
            "persona": "unavailable",
            "local_llm": "unavailable",
            "external_llm": "unavailable",
            "embedding": "unavailable",
            "worker_pool": "unavailable",
            "tts": "unavailable",
            "graph_memory": "unavailable",
        }

    database = "ok" if results[0] else "unavailable"
    persona = "ok" if results[1] else "unavailable"
    external_llm = _capability_state(results[2])
    local_llm = _capability_state(results[3])
    embedding = _capability_state(results[4])
    worker_pool = _capability_state(results[5])
    tts = _capability_state(results[6])
    graph_memory = _capability_state(results[7])

    report = {
        "database": database,
        "persona": persona,
        "local_llm": local_llm,
        "external_llm": external_llm,
        "embedding": embedding,
        "worker_pool": worker_pool,
        "tts": tts,
        "graph_memory": graph_memory,
    }

    # Core hard dependencies: database + active persona (+ graph memory when neo4j).
    core_ok = database == "ok" and persona == "ok" and graph_memory != "unavailable"
    # LLM serving: LOCAL_ONLY is served by local_llm, EXTERNAL_ONLY by external_llm.
    # Either source being available keeps chat functional; a source that is merely
    # not configured must not block the other.
    llm_serving = _is_serving(local_llm) or _is_serving(external_llm)
    if not core_ok or not llm_serving:
        return {"status": "not_ready", **report}

    # Degraded only when a CONFIGURED capability is impaired; ``not_configured``
    # capabilities (absent external provider, no GPU pool worker, in-memory graph)
    # never degrade the global status.
    degraded = any(
        capability in {"degraded", "unavailable"}
        for capability in report.values()
        if capability != "not_configured"
    )
    return {"status": "degraded" if degraded else "ready", **report}


async def capability_report() -> dict[str, str]:
    """Independent per-capability status interface (no global ready decision)."""
    report = await readiness_report()
    report.pop("status", None)
    return report
