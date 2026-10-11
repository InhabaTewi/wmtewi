from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.auth import PASSWORD_ALGORITHM, create_auth_session, verify_password
from apps.control_api.dependencies import get_knowledge_service, get_provider_router, get_qq_outbound_sender, get_session
from packages.channels import QQChannelService, QQOutboundSender, onebot_to_channel_message
from packages.chat.service import ChatService
from packages.inference_jobs.service import InferenceJobLeaseError, InferenceJobNotFoundError, InferenceJobService
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService
from packages.local_model.service import LocalModelNotFoundError, LocalModelService, LocalModelValidationError
from packages.memory.service import MemoryNotFoundError, MemoryService
from packages.memory.workspace import MemoryWorkspaceFilters, MemoryWorkspaceService
from packages.memory.workspace_edit import MemoryWorkspaceConflictError, MemoryWorkspaceEditError, MemoryWorkspaceEditService, MemoryWorkspaceNotFoundError
from packages.persona.repository import PersonaRepository
from packages.auth import PASSWORD_ALGORITHM, create_auth_session, hash_password, verify_password
from packages.persistence.models import (
    AuthSession,
    ChannelEvent,
    InferenceJob,
    InteractionTrace,
    KnowledgeChunk,
    KnowledgeDocument,
    MemoryAtomRecord,
    MemoryLink,
    Message,
    PersonaVersion,
    SessionRecord,
    User,
    AdminOperationAuditEvent,
    UserManagementAuditEvent,
    UserPasswordCredential,
    WorkerNode,
)
from packages.providers import ProviderRouter, ProviderUnavailableError
from packages.schemas.admin import (
    AdminKnowledgeRead,
    AdminMemoryRead,
    AdminOverviewRead,
    AdminPersonaRead,
    AdminProviderRead,
    AdminSessionRead,
    AdminTraceRead,
    AdminWorkerRead,
    DialogueLabCapabilityRead,
    DialogueLabDebugContextRead,
    DialogueLabModelRuntimeRead,
    DialogueLabOverviewRead,
    DialogueLabQQChannelRead,
    MemoryWorkspaceRead,
)
from packages.operations.service import OperationConfirmationError, OperationsError, OperationsService
from packages.qq_login import QQLoginError, QQLoginService
from packages.schemas.operations import OperationRequest, OperationResultRead, OperationsReportsRead, OperationsStatusRead
from packages.schemas.qq_login import QQLoginAction, QQLoginActionRead, QQLoginActionRequest, QQLoginStatusRead
from packages.schemas.memory_workspace_edit import MemoryWorkspaceAuditRead, MemoryWorkspaceClearPreviewRead, MemoryWorkspaceClearPreviewRequest, MemoryWorkspaceDeleteRequest, MemoryWorkspaceDeleteResultRead, MemoryWorkspaceDeleteSchemaRead, MemoryWorkspaceEditPatch, MemoryWorkspaceEditResultRead, MemoryWorkspaceEditSchemaRead, MemoryWorkspaceRevisionRead
from packages.schemas.channel import ChannelOutboundRead, ChannelWebhookResponse
from packages.schemas.character_card import CCv3ImportRequest, CharacterCardDetailRead, CharacterCardPatch, CharacterCardRead, CharacterCardWrite, CharacterGroupBindingWrite, CharacterScopeBindingRead, CharacterScopeBindingWrite, ConfirmRequest, RollbackRequest
from packages.schemas.shared_config import ProfilePatch, ProfileRead, ProfileWrite, ProviderConfigPatch, ProviderConfigRead, SharedConfigPatch, SharedConfigRead
from packages.schemas.chat import ChatRequest, ChatResult
from packages.schemas.inference import (
    InferenceJobClaim,
    InferenceJobClaimRequest,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobInfo,
)
from packages.schemas.knowledge import KnowledgeDocumentCreate, KnowledgeDocumentRead, KnowledgeSearchResponse
from packages.schemas.local_model import (
    DatasetCreate,
    DatasetDetailRead,
    DatasetRead,
    DatasetValidateRequest,
    DatasetValidationRead,
    EvalRunCreate,
    EvalRunRead,
    LocalModelOverviewRead,
    ModelVersionCreate,
    ModelVersionRead,
    PlaygroundChatCreate,
    PlaygroundChatRead,
    TrainingJobCreate,
    TrainingJobRead,
    WorkerRead,
    WorkerToggle,
)
from packages.schemas.memory import (
    MemoryAtom,
    MemoryCandidateCreate,
    MemorySearchRequest,
    MemorySupersedeRequest,
)
from packages.schemas.persona import PersonaVersionRead
from packages.schemas.qq import OneBotEvent
from packages.schemas.user import (
    AuthTokenRead,
    DevLoginRequest,
    PasswordLoginRequest,
    UserChatMessageCreate,
    UserChatMessageResult,
    UserMessageRead,
    UserRead,
    UserManagementCreate,
    UserManagementPasswordReset,
    UserManagementRead,
    UserManagementRolePatch,
    UserManagementStatusPatch,
    UserSessionCreate,
    UserSessionRead,
)
from packages.schemas.worker import (
    WorkerCapability,
    WorkerHeartbeatRequest,
    WorkerHeartbeatResponse,
    WorkerInfo,
    WorkerRegisterRequest,
    WorkerRegisterResponse,
)
from packages.worker_nodes.service import WorkerNotFoundError, WorkerRegistryService
from packages.dialogue_lab import CAPABILITIES
from packages.dialogue_debug import DialogueDebugError, DialogueDebugService
from packages.fixed_qa.service import FixedQAService, FixedQAValidationError
from packages.graph_memory.graphiti_mapper import GraphitiToGraphMemoryMapper
from packages.graph_memory.service import GraphMemoryValidationError, graph_memory_service
from packages.production_graph_runtime import configure_production_graph_runtime
from packages.runtime_composition import get_runtime_composition, graph_memory_store
from packages.schemas.fixed_qa import FixedQAImportRequest, FixedQASummaryRead
from packages.schemas.graph_memory import GraphMemoryImportRequest, GraphMemorySummaryRead, GraphitiStyleGraphImportDTO
from packages.search_gateway import SearchGatewayError, SearchGatewayService
from packages.character_cards.service import CharacterCardNotFoundError, CharacterCardService, CharacterCardValidationError
from packages.schemas.dialogue_debug import DebugSendRead, DebugSendRequest, DebugSessionClear, DebugSessionCreate, DebugSessionDetailRead, DebugSessionRead, DebugSessionSwitchCard
from packages.schemas.search_gateway import SearchCacheRead, SearchCrawlDryRunRead, SearchCrawlTaskRead, SearchEvidenceRead, SearchQueryRead, SearchQueryRequest, SearchSourceRead
from packages.shared_config.service import ConfigError, SharedConfigService
from packages.persistence.models import CharacterScopeBinding

configure_production_graph_runtime()
app = FastAPI(title="Inaba AI Control API", version="0.1.0")
ANONYMOUS_PATHS = {"/health", "/health/live", "/health/ready"}
PROTECTED_PATH_PREFIX = "/api/"


@app.exception_handler(RequestValidationError)
async def redact_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": [{key: item[key] for key in ("loc", "msg", "type") if key in item} for item in error.errors()]})


@app.middleware("http")
async def require_service_authentication(request: Request, call_next):
    if request.url.path.startswith(PROTECTED_PATH_PREFIX) and not dependencies.is_valid_service_authorization(
        request.headers.get("Authorization")
    ):
        return JSONResponse(
            status_code=401,
            content={"detail": "Unauthorized"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "inaba-core"}


@app.post("/admin/fixed-qa/import", response_model=FixedQASummaryRead)
def import_fixed_qa(
    request: FixedQAImportRequest,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> FixedQASummaryRead:
    try:
        return FixedQAService(session).import_artifact(request)
    except FixedQAValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/admin/fixed-qa/{character_key}", response_model=FixedQASummaryRead)
def fixed_qa_summary(
    character_key: str,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> FixedQASummaryRead:
    return FixedQAService(session).summary(character_key)


@app.post("/admin/graph-memory/import", response_model=GraphMemorySummaryRead)
def import_graph_memory(
    request: GraphMemoryImportRequest,
    _: User = Depends(dependencies.require_current_admin_user),
) -> GraphMemorySummaryRead:
    try:
        store = graph_memory_store() or graph_memory_service
        return store.import_artifact(request)
    except GraphMemoryValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/admin/import/inaba-miyume/graphiti-memory", response_model=GraphMemorySummaryRead)
def import_graphiti_memory(request: GraphitiStyleGraphImportDTO, _: User = Depends(dependencies.require_current_admin_user)) -> GraphMemorySummaryRead:
    if request.character_key != "inaba-miyume":
        raise HTTPException(status_code=422, detail="Artifact character does not match import target")
    try:
        store = graph_memory_store() or graph_memory_service
        return store.import_artifact(GraphitiToGraphMemoryMapper().map(request))
    except GraphMemoryValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/admin/graph-memory/{character_key}", response_model=GraphMemorySummaryRead)
def graph_memory_summary(
    character_key: str,
    topic: str | None = Query(default=None, max_length=128),
    _: User = Depends(dependencies.require_current_admin_user),
) -> GraphMemorySummaryRead:
    store = graph_memory_store() or graph_memory_service
    return store.summary(character_key, topic)


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return health()


@app.get("/health/ready")
async def health_ready() -> Response:
    report = await dependencies.readiness_report()
    return JSONResponse(status_code=200 if report["status"] != "not_ready" else 503, content=report)


@app.post("/channels/qq/onebot/events", response_model=ChannelWebhookResponse, response_model_exclude_none=True)
async def receive_qq_onebot_event(
    event: OneBotEvent,
    _: None = Depends(dependencies.require_qq_channel_authorization),
    session: Session = Depends(get_session),
    router: ProviderRouter = Depends(get_provider_router),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    outbound_sender: QQOutboundSender = Depends(get_qq_outbound_sender),
) -> ChannelWebhookResponse:
    adapted = onebot_to_channel_message(event)
    if adapted.message is None:
        return ChannelWebhookResponse(action=adapted.action)
    try:
        result = await QQChannelService(session, router, knowledge_service).process(
            adapted.message,
            display_name=adapted.display_name or adapted.message.channel_user_key,
            message_id=adapted.message_id,
            outbound_sender=outbound_sender,
            outbound_enabled=dependencies.settings.qq_outbound_enabled,
            outbound_kind=adapted.outbound_kind or "private",
            outbound_target=adapted.outbound_target or adapted.message.channel_user_key,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return ChannelWebhookResponse(
        action=result.action,
        message=result.reply.content if result.reply is not None else None,
        outbound=ChannelOutboundRead(
            enabled=result.outbound.enabled,
            status=result.outbound.status.split(":", maxsplit=1)[0],
        ) if result.outbound is not None else None,
    )


@app.post("/auth/dev-login", response_model=AuthTokenRead)
def dev_login(login: DevLoginRequest, request: Request, session: Session = Depends(get_session)) -> AuthTokenRead:
    if not dependencies.settings.enable_dev_auth:
        raise HTTPException(status_code=404, detail="Not found")
    user = session.scalar(select(User).where(User.username == login.username))
    if user is None:
        user = User(
            display_name=login.display_name or login.username,
            username=login.username,
            auth_type="dev",
            is_active=True,
            is_admin=login.admin,
        )
        session.add(user)
        session.flush()
    elif not user.is_active:
        raise HTTPException(status_code=403, detail="User is inactive")
    elif login.admin:
        user.is_admin = True
    auth_session, token = create_auth_session(
        session,
        user,
        ttl_seconds=dependencies.settings.auth_session_ttl_seconds,
        user_agent=request.headers.get("user-agent"),
        client_ip=request.client.host if request.client is not None else None,
    )
    session.commit()
    return AuthTokenRead(access_token=token, expires_at=auth_session.expires_at, user=_user_read(user))


def _invalid_login() -> HTTPException:
    return HTTPException(status_code=401, detail="Invalid credentials", headers={"WWW-Authenticate": "Bearer"})


ROLE_PERMISSIONS = {
    "admin": ["admin.users.manage", "workspace.all", "audit.read", "dangerous.execute"],
    "operator": ["workspace.read", "dialogue_lab.use", "qq.status.read", "config.read"],
    "editor": ["workspace.read", "config.edit", "memory.query"],
    "viewer": ["workspace.read", "config.summary.read", "memory.query.read"],
}


def _user_read(user: User) -> UserRead:
    return UserRead.model_validate(user).model_copy(update={"permissions": ROLE_PERMISSIONS.get(user.role, [])})


def _require_password_strength(password: str) -> None:
    if len(password) < 12 or not any(char.islower() for char in password) or not any(char.isupper() for char in password) or not any(char.isdigit() for char in password):
        raise HTTPException(status_code=422, detail="Password must contain at least 12 characters with upper-case, lower-case, and numeric characters")


def _admin_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))) or 0)


def _revoke_user_sessions(session: Session, user_id: UUID) -> None:
    for auth_session in session.scalars(select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))):
        auth_session.revoked_at = datetime.now(UTC)


def _audit_user_management(session: Session, actor: User, target: User, action: str, metadata: dict[str, object]) -> None:
    session.add(UserManagementAuditEvent(actor_user_id=actor.id, target_user_id=target.id, action=action, metadata_=metadata))


@app.post("/auth/login", response_model=AuthTokenRead)
def password_login(login: PasswordLoginRequest, request: Request, session: Session = Depends(get_session)) -> AuthTokenRead:
    identifier = login.identifier
    user = session.scalar(select(User).where((User.username == identifier) | (User.email == identifier)))
    credential = session.scalar(select(UserPasswordCredential).where(UserPasswordCredential.user_id == user.id)) if user else None
    password = login.password.get_secret_value()
    valid = (
        user is not None
        and user.is_active
        and credential is not None
        and not credential.disabled
        and (credential.locked_until is None or credential.locked_until > datetime.now(UTC))
        and credential.password_algorithm == PASSWORD_ALGORITHM
        and verify_password(password, credential.password_hash)
    )
    if not valid:
        if credential is not None:
            credential.failed_attempt_count += 1
            session.commit()
        raise _invalid_login()
    credential.failed_attempt_count = 0
    auth_session, token = create_auth_session(
        session,
        user,
        ttl_seconds=dependencies.settings.auth_session_ttl_seconds,
        user_agent=request.headers.get("user-agent"),
        client_ip=request.client.host if request.client is not None else None,
    )
    session.commit()
    return AuthTokenRead(access_token=token, expires_at=auth_session.expires_at, user=_user_read(user))


@app.get("/me", response_model=UserRead)
def get_me(current_user: User = Depends(dependencies.require_current_user)) -> UserRead:
    return _user_read(current_user)


def _user_management_read(session: Session, user: User) -> UserManagementRead:
    last_login_at = session.scalar(select(func.max(AuthSession.last_used_at)).where(AuthSession.user_id == user.id))
    return UserManagementRead(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        enabled=user.is_active,
        created_at=user.created_at,
        updated_at=user.updated_at,
        last_login_at=last_login_at,
    )


@app.get("/admin/operations/status", response_model=OperationsStatusRead)
def admin_operations_status(
    _: User = Depends(dependencies.require_current_admin_user),
    operations: OperationsService = Depends(dependencies.get_operations_service),
) -> dict[str, object]:
    return operations.status()


@app.get("/admin/operations/napcat/status")
def admin_napcat_status(
    _: User = Depends(dependencies.require_current_admin_user),
    operations: OperationsService = Depends(dependencies.get_operations_service),
) -> dict[str, object]:
    return operations.read("napcat.status")


@app.get("/admin/operations/release/status")
def admin_release_status(
    _: User = Depends(dependencies.require_current_admin_user),
    operations: OperationsService = Depends(dependencies.get_operations_service),
) -> dict[str, object]:
    return operations.read("release.status")


@app.get("/admin/operations/reports", response_model=OperationsReportsRead)
def admin_operations_reports(
    _: User = Depends(dependencies.require_current_admin_user),
    operations: OperationsService = Depends(dependencies.get_operations_service),
) -> dict[str, object]:
    result = operations.read("reports.list")
    return {"reports": result.get("reports", [])}


def _execute_admin_operation(
    action: str,
    request: OperationRequest,
    current_user: User,
    operations: OperationsService,
) -> OperationResultRead:
    try:
        return operations.write(current_user, action, request)
    except OperationConfirmationError as exc:
        raise HTTPException(status_code=422, detail="Confirmation phrase rejected") from exc
    except OperationsError as exc:
        raise HTTPException(status_code=503, detail="Operation unavailable") from exc


@app.post("/admin/operations/napcat/start", response_model=OperationResultRead)
def admin_napcat_start(request: OperationRequest, current_user: User = Depends(dependencies.require_current_admin_user), operations: OperationsService = Depends(dependencies.get_operations_service)) -> OperationResultRead:
    return _execute_admin_operation("napcat.start", request, current_user, operations)


@app.post("/admin/operations/napcat/stop", response_model=OperationResultRead)
def admin_napcat_stop(request: OperationRequest, current_user: User = Depends(dependencies.require_current_admin_user), operations: OperationsService = Depends(dependencies.get_operations_service)) -> OperationResultRead:
    return _execute_admin_operation("napcat.stop", request, current_user, operations)


@app.post("/admin/operations/napcat/login-gateway/create", response_model=OperationResultRead)
def admin_napcat_login_gateway_create(request: OperationRequest, current_user: User = Depends(dependencies.require_current_admin_user), operations: OperationsService = Depends(dependencies.get_operations_service)) -> OperationResultRead:
    return _execute_admin_operation("napcat.login_gateway.create", request, current_user, operations)


@app.post("/admin/operations/napcat/login-gateway/close", response_model=OperationResultRead)
def admin_napcat_login_gateway_close(request: OperationRequest, current_user: User = Depends(dependencies.require_current_admin_user), operations: OperationsService = Depends(dependencies.get_operations_service)) -> OperationResultRead:
    return _execute_admin_operation("napcat.login_gateway.close", request, current_user, operations)


@app.get("/admin/users", response_model=list[UserManagementRead])
def list_managed_users(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[UserManagementRead]:
    del current_user
    return [_user_management_read(session, user) for user in session.scalars(select(User).order_by(User.created_at.desc()))]


@app.post("/admin/users", response_model=UserManagementRead, status_code=201)
def create_managed_user(
    request: UserManagementCreate,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> UserManagementRead:
    password = request.initial_password.get_secret_value()
    _require_password_strength(password)
    if session.scalar(select(User).where(User.username == request.username)) is not None:
        raise HTTPException(status_code=409, detail="Username already exists")
    user = User(
        username=request.username,
        display_name=request.display_name,
        auth_type="password",
        is_active=request.enabled,
        is_admin=request.role == "admin",
        role=request.role,
    )
    session.add(user)
    session.flush()
    session.add(UserPasswordCredential(
        user_id=user.id,
        password_hash=hash_password(password),
        password_algorithm=PASSWORD_ALGORITHM,
        must_change_password=True,
        disabled=not request.enabled,
    ))
    _audit_user_management(session, current_user, user, "create", {"role": request.role, "enabled": request.enabled})
    session.commit()
    return _user_management_read(session, user)


@app.patch("/admin/users/{user_id}/role", response_model=UserManagementRead)
def update_managed_user_role(
    user_id: UUID,
    request: UserManagementRolePatch,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> UserManagementRead:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required")
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "admin" and request.role != "admin" and user.is_active and _admin_count(session) <= 1:
        raise HTTPException(status_code=409, detail="The last active administrator cannot be demoted")
    old_role = user.role
    user.role = request.role
    user.is_admin = request.role == "admin"
    _revoke_user_sessions(session, user.id)
    _audit_user_management(session, current_user, user, "role_change", {"from": old_role, "to": request.role})
    session.commit()
    return _user_management_read(session, user)


@app.patch("/admin/users/{user_id}/status", response_model=UserManagementRead)
def update_managed_user_status(
    user_id: UUID,
    request: UserManagementStatusPatch,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> UserManagementRead:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required")
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if not request.enabled and user.role == "admin" and user.is_active and _admin_count(session) <= 1:
        raise HTTPException(status_code=409, detail="The last active administrator cannot be disabled")
    user.is_active = request.enabled
    credential = session.scalar(select(UserPasswordCredential).where(UserPasswordCredential.user_id == user.id))
    if credential is not None:
        credential.disabled = not request.enabled
    if not request.enabled:
        _revoke_user_sessions(session, user.id)
    _audit_user_management(session, current_user, user, "status_change", {"enabled": request.enabled})
    session.commit()
    return _user_management_read(session, user)


@app.post("/admin/users/{user_id}/reset-password", status_code=204)
def reset_managed_user_password(
    user_id: UUID,
    request: UserManagementPasswordReset,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> Response:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required")
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    password = request.new_password.get_secret_value()
    _require_password_strength(password)
    credential = session.scalar(select(UserPasswordCredential).where(UserPasswordCredential.user_id == user.id))
    if credential is None:
        raise HTTPException(status_code=409, detail="User has no password credential")
    credential.password_hash = hash_password(password)
    credential.password_algorithm = PASSWORD_ALGORITHM
    credential.password_updated_at = datetime.now(UTC)
    credential.must_change_password = True
    credential.failed_attempt_count = 0
    credential.locked_until = None
    if request.revoke_sessions:
        _revoke_user_sessions(session, user.id)
    _audit_user_management(session, current_user, user, "password_reset", {"sessions_revoked": request.revoke_sessions})
    session.commit()
    return Response(status_code=204)


@app.post("/auth/logout", status_code=204)
def logout(auth_session: AuthSession = Depends(dependencies.get_current_auth_session), session: Session = Depends(get_session)) -> Response:
    auth_session.revoked_at = datetime.now(UTC)
    session.commit()
    return Response(status_code=204)


def _owned_session(session_id: str, current_user: User, session: Session) -> SessionRecord:
    record = session.get(SessionRecord, session_id)
    if record is None or record.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Session not found")
    return record


@app.post("/user/sessions", response_model=UserSessionRead, status_code=201)
def create_user_session(
    request: UserSessionCreate,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> UserSessionRead:
    record = SessionRecord(
        id=str(uuid4()),
        channel="web",
        user_id=str(current_user.id),
        owner_user_id=current_user.id,
        channel_user_key=str(current_user.id),
        title=request.title,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return UserSessionRead.model_validate(record)


@app.get("/user/sessions", response_model=list[UserSessionRead])
def list_user_sessions(
    current_user: User = Depends(dependencies.require_current_user), session: Session = Depends(get_session)
) -> list[UserSessionRead]:
    records = session.scalars(
        select(SessionRecord)
        .where(SessionRecord.owner_user_id == current_user.id)
        .order_by(SessionRecord.updated_at.desc())
    ).all()
    return [UserSessionRead.model_validate(record) for record in records]


@app.get("/user/sessions/{session_id}", response_model=UserSessionRead)
def get_user_session(
    session_id: str,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> UserSessionRead:
    return UserSessionRead.model_validate(_owned_session(session_id, current_user, session))


@app.get("/user/sessions/{session_id}/messages", response_model=list[UserMessageRead])
def list_user_session_messages(
    session_id: str,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> list[UserMessageRead]:
    _owned_session(session_id, current_user, session)
    messages = session.scalars(select(Message).where(Message.session_id == session_id).order_by(Message.created_at)).all()
    return [UserMessageRead.model_validate(message) for message in messages]


def _preview(value: str, limit: int = 160) -> str:
    normalized = " ".join(value.split())
    return normalized if len(normalized) <= limit else f"{normalized[:limit - 1]}..."


def _count(session: Session, entity) -> int:
    return int(session.scalar(select(func.count()).select_from(entity)) or 0)


def _dialogue_lab_capabilities() -> list[DialogueLabCapabilityRead]:
    return [DialogueLabCapabilityRead(**capability.__dict__) for capability in CAPABILITIES]


async def _admin_provider_projection() -> AdminProviderRead:
    mode = dependencies.settings.llm_provider_mode
    return AdminProviderRead(
        mode=mode,
        readiness=await dependencies.check_llm_readiness(),
        cloud_configured=dependencies.settings.llm_base_url is not None and dependencies.settings.llm_api_key is not None,
        local_worker_enabled=mode in {"local_worker", "prefer_local_with_cloud_fallback"},
        fallback_enabled=mode == "prefer_local_with_cloud_fallback",
    )


@app.get("/admin/overview", response_model=AdminOverviewRead)
async def get_admin_overview(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> AdminOverviewRead:
    del current_user
    worker_statuses = {
        status: int(count)
        for status, count in session.execute(select(WorkerNode.status, func.count()).group_by(WorkerNode.status)).all()
    }
    queue = {
        status: int(count)
        for status, count in session.execute(select(InferenceJob.status, func.count()).group_by(InferenceJob.status)).all()
    }
    return AdminOverviewRead(
        readiness=await dependencies.readiness_report(),
        provider_mode=dependencies.settings.llm_provider_mode,
        worker_statuses=worker_statuses,
        session_count=_count(session, SessionRecord),
        message_count=_count(session, Message),
        knowledge_document_count=_count(session, KnowledgeDocument),
        memory_count=_count(session, MemoryAtomRecord),
        persona_count=_count(session, PersonaVersion),
        user_count=_count(session, User),
        trace_count=_count(session, InteractionTrace),
        queue=queue,
    )


@app.get("/admin/dialogue-lab/capabilities", response_model=list[DialogueLabCapabilityRead])
def get_dialogue_lab_capabilities(
    current_user: User = Depends(dependencies.require_current_admin_user),
) -> list[DialogueLabCapabilityRead]:
    del current_user
    return _dialogue_lab_capabilities()


@app.get("/admin/dialogue-lab/overview", response_model=DialogueLabOverviewRead)
async def get_dialogue_lab_overview(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> DialogueLabOverviewRead:
    del current_user
    capabilities = _dialogue_lab_capabilities()
    return DialogueLabOverviewRead(
        readiness=await dependencies.readiness_report(),
        capability_count=len(capabilities),
        enabled_count=sum(item.enabled for item in capabilities),
        planned_count=sum(not item.enabled for item in capabilities),
        persona_count=_count(session, PersonaVersion),
        memory_count=_count(session, MemoryAtomRecord),
        knowledge_document_count=_count(session, KnowledgeDocument),
        trace_count=_count(session, InteractionTrace),
        session_count=_count(session, SessionRecord),
    )


@app.get("/admin/dialogue-lab/personas", response_model=list[AdminPersonaRead])
def get_dialogue_lab_personas(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminPersonaRead]:
    return get_admin_persona(current_user, session)


@app.get("/admin/dialogue-lab/model-runtime", response_model=DialogueLabModelRuntimeRead)
async def get_dialogue_lab_model_runtime(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> DialogueLabModelRuntimeRead:
    del current_user
    summary = SharedConfigService(session).runtime_summary()
    provider = await _admin_provider_projection()
    worker_statuses = {
        status: int(count)
        for status, count in session.execute(select(WorkerNode.status, func.count()).group_by(WorkerNode.status)).all()
    }
    queue = {
        status: int(count)
        for status, count in session.execute(select(InferenceJob.status, func.count()).group_by(InferenceJob.status)).all()
    }
    return DialogueLabModelRuntimeRead(provider=provider, worker_statuses=worker_statuses, queue=queue, **summary)


@app.get("/admin/dialogue-lab/memory", response_model=list[AdminMemoryRead])
def get_dialogue_lab_memory(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminMemoryRead]:
    return get_admin_memory(current_user, session)


@app.get("/admin/dialogue-lab/memory-workspace", response_model=MemoryWorkspaceRead)
def get_memory_workspace(
    scope: str | None = None,
    card_id: str | None = None,
    session_id: str | None = None,
    user_id: str | None = None,
    semantic_type: str | None = None,
    role: str | None = None,
    source: str | None = None,
    keyword: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    page_size: int | None = Query(default=None, ge=1, le=100),
    page: int = Query(default=1, ge=1),
    view: str = Query(default="atoms", pattern="^(atoms|timeline|relationships|turns|training_examples)$"),
    sort_by: str | None = None,
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> MemoryWorkspaceRead:
    del current_user
    filters = MemoryWorkspaceFilters(scope=scope, card_id=card_id, session_id=session_id, user_id=user_id, semantic_type=semantic_type, role=role, source=source, keyword=keyword, limit=page_size or limit, page=page)
    workspace = MemoryWorkspaceService(session)
    try:
        workspace.validate_sort(view, sort_by, sort_order)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    atoms = workspace.atoms(filters, sort_by if view == "atoms" else None, sort_order)
    turns = workspace.turns(filters, sort_by if view == "turns" else None, sort_order)
    training_examples = workspace.training_examples(filters, sort_by if view == "training_examples" else None, sort_order)
    all_atom_ids = workspace.atom_ids(filters)
    relationships = workspace.relationships(all_atom_ids, filters if view == "relationships" else None, sort_by if view == "relationships" else None, sort_order)
    totals = {"atoms": workspace.atom_count(filters), "timeline": workspace.atom_count(filters), "relationships": len(workspace.relationships(all_atom_ids)), "turns": workspace.turn_count(filters), "training_examples": workspace.training_count()}
    return MemoryWorkspaceRead(
        summary={"memory_atoms": totals["atoms"], "timeline_events": totals["timeline"], "relationship_edges": totals["relationships"], "raw_turns": totals["turns"], "training_examples": totals["training_examples"]},
        filters={"scope": scope, "card_id": card_id, "session_id": session_id, "user_id": user_id, "semantic_type": semantic_type, "role": role, "source": source, "keyword": keyword, "limit": filters.limit, "page": page, "view": view, "sort_by": sort_by, "sort_order": sort_order},
        atoms=atoms,
        timeline=workspace.timeline(atoms),
        relationships=relationships,
        turns=turns,
        training_examples=training_examples,
        pagination={"page": page, "page_size": filters.limit, "totals": totals},
    )


@app.get("/admin/dialogue-lab/memory-workspace/{view_type}/{record_id}/edit-schema", response_model=MemoryWorkspaceEditSchemaRead)
def get_memory_workspace_edit_schema(
    view_type: str,
    record_id: str,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> MemoryWorkspaceEditSchemaRead:
    del current_user
    try:
        return MemoryWorkspaceEditService(session).schema(view_type, record_id)
    except (ValueError, MemoryWorkspaceNotFoundError) as error:
        raise HTTPException(status_code=404, detail="Memory Workspace record not found.") from error


@app.get("/admin/dialogue-lab/memory-workspace/{view_type}/{record_id}/delete-schema", response_model=MemoryWorkspaceDeleteSchemaRead)
def get_memory_workspace_delete_schema(
    view_type: str,
    record_id: str,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> MemoryWorkspaceDeleteSchemaRead:
    del current_user
    try:
        return MemoryWorkspaceEditService(session).delete_schema(view_type, record_id)
    except MemoryWorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="Memory Workspace record not found.") from error


@app.patch("/admin/dialogue-lab/memory-workspace/{view_type}/{record_id}", response_model=MemoryWorkspaceEditResultRead)
def patch_memory_workspace_record(
    view_type: str,
    record_id: str,
    patch: MemoryWorkspaceEditPatch,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> MemoryWorkspaceEditResultRead:
    if view_type != "atom":
        raise HTTPException(status_code=400, detail="This Memory Workspace view is read-only in T09-11D-4A.")
    service = MemoryWorkspaceEditService(session)
    try:
        record_hash, record = service.patch_atom(record_id, patch.expected_record_hash, patch.confirm, patch.payload, current_user, patch.reason)
        return MemoryWorkspaceEditResultRead(record_hash=record_hash, record=record)
    except MemoryWorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="Memory Workspace record not found.") from error
    except MemoryWorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail="Memory Workspace record changed; reload before editing.") from error
    except MemoryWorkspaceEditError as error:
        raise HTTPException(status_code=400, detail="Memory Workspace edit rejected.") from error


@app.delete("/admin/dialogue-lab/memory-workspace/{view_type}/{record_id}", response_model=MemoryWorkspaceDeleteResultRead)
def delete_memory_workspace_record(
    view_type: str,
    record_id: str,
    delete: MemoryWorkspaceDeleteRequest,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> MemoryWorkspaceDeleteResultRead:
    if view_type != "atom":
        raise HTTPException(status_code=400, detail="This Memory Workspace view has no D-5A safe delete contract.")
    service = MemoryWorkspaceEditService(session)
    try:
        record_hash, record = service.delete_atom(record_id, delete.expected_record_hash, delete.confirm, current_user, delete.reason)
        return MemoryWorkspaceDeleteResultRead(record_hash=record_hash, record=record)
    except MemoryWorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="Memory Workspace record not found.") from error
    except MemoryWorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail="Memory Workspace record changed or is already inactive; reload before deleting.") from error
    except MemoryWorkspaceEditError as error:
        raise HTTPException(status_code=400, detail="Memory Workspace delete rejected.") from error


@app.post("/admin/dialogue-lab/memory-workspace/clear-preview", response_model=MemoryWorkspaceClearPreviewRead)
def preview_memory_workspace_clear(
    preview: MemoryWorkspaceClearPreviewRequest,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> MemoryWorkspaceClearPreviewRead:
    del current_user
    return MemoryWorkspaceClearPreviewRead(**MemoryWorkspaceEditService(session).clear_preview(**preview.model_dump()))


@app.get("/admin/dialogue-lab/memory-workspace/{view_type}/{record_id}/revisions", response_model=list[MemoryWorkspaceRevisionRead])
def get_memory_workspace_revisions(
    view_type: str,
    record_id: str,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[MemoryWorkspaceRevisionRead]:
    del current_user
    return [MemoryWorkspaceRevisionRead(**row) for row in MemoryWorkspaceEditService(session).revisions(view_type, record_id)]


@app.get("/admin/dialogue-lab/memory-workspace/audit", response_model=list[MemoryWorkspaceAuditRead])
def get_memory_workspace_audit(
    view_type: str | None = None,
    record_id: str | None = None,
    action: str | None = None,
    result: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[MemoryWorkspaceAuditRead]:
    del current_user
    return [MemoryWorkspaceAuditRead(**row) for row in MemoryWorkspaceEditService(session).audit(view_type, record_id, action, result, limit)]


@app.get("/admin/dialogue-lab/knowledge", response_model=list[AdminKnowledgeRead])
def get_dialogue_lab_knowledge(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminKnowledgeRead]:
    return get_admin_knowledge(current_user, session)


@app.get("/admin/dialogue-lab/debug-context", response_model=DialogueLabDebugContextRead)
def get_dialogue_lab_debug_context(
    current_user: User = Depends(dependencies.require_current_admin_user),
) -> DialogueLabDebugContextRead:
    del current_user
    return DialogueLabDebugContextRead(
        raw_request_available=False,
        prompt_preview_mode="safe_summary_only",
        message="Raw prompts and provider requests are unavailable; E-1 provides redacted send-only summaries.",
    )


def _debug_service(session: Session, router: ProviderRouter, knowledge_service: KnowledgeService) -> DialogueDebugService:
    return DialogueDebugService(
        session,
        router,
        knowledge_service,
        graph_context_provider=get_runtime_composition().graph_context_provider,
    )


@app.post("/admin/dialogue-lab/debug-sessions", response_model=DebugSessionRead, status_code=201)
def create_dialogue_debug_session(request: DebugSessionCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session), router: ProviderRouter = Depends(get_provider_router), knowledge_service: KnowledgeService = Depends(get_knowledge_service)) -> DebugSessionRead:
    service = _debug_service(session, router, knowledge_service)
    try:
        return service._read(service.create(current_user, request.scope, request.card_id))
    except DialogueDebugError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/admin/dialogue-lab/debug-sessions", response_model=list[DebugSessionRead])
def list_dialogue_debug_sessions(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session), router: ProviderRouter = Depends(get_provider_router), knowledge_service: KnowledgeService = Depends(get_knowledge_service)) -> list[DebugSessionRead]:
    service = _debug_service(session, router, knowledge_service)
    return [service._read(item) for item in service.list(current_user)]


@app.get("/admin/dialogue-lab/debug-sessions/{debug_id}", response_model=DebugSessionDetailRead)
def get_dialogue_debug_session(debug_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session), router: ProviderRouter = Depends(get_provider_router), knowledge_service: KnowledgeService = Depends(get_knowledge_service)) -> DebugSessionDetailRead:
    try:
        return _debug_service(session, router, knowledge_service).read(debug_id, current_user)
    except DialogueDebugError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/admin/dialogue-lab/debug-sessions/{debug_id}/switch-card", response_model=DebugSessionRead)
def switch_dialogue_debug_card(debug_id: str, request: DebugSessionSwitchCard, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session), router: ProviderRouter = Depends(get_provider_router), knowledge_service: KnowledgeService = Depends(get_knowledge_service)) -> DebugSessionRead:
    service = _debug_service(session, router, knowledge_service)
    try:
        return service._read(service.switch_card(debug_id, request.card_id, current_user))
    except DialogueDebugError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/admin/dialogue-lab/debug-sessions/{debug_id}/clear", status_code=204)
def clear_dialogue_debug_session(debug_id: str, request: DebugSessionClear, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session), router: ProviderRouter = Depends(get_provider_router), knowledge_service: KnowledgeService = Depends(get_knowledge_service)) -> Response:
    try:
        _debug_service(session, router, knowledge_service).clear(debug_id, current_user)
    except DialogueDebugError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=204)


@app.post("/admin/dialogue-lab/search/query", response_model=SearchQueryRead)
def search_dialogue_lab(request: SearchQueryRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> SearchQueryRead:
    del current_user
    try:
        return SearchGatewayService(session).search(request.query, request.mode, request.use_cache)
    except SearchGatewayError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/admin/dialogue-lab/search/cache", response_model=list[SearchCacheRead])
def list_search_cache(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[SearchCacheRead]:
    del current_user
    return SearchGatewayService(session).list_cache()


@app.get("/admin/dialogue-lab/search/evidence", response_model=list[SearchEvidenceRead])
def list_search_evidence(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[SearchEvidenceRead]:
    del current_user
    return SearchGatewayService(session).list_evidence()


@app.get("/admin/dialogue-lab/search/evidence/{evidence_id}", response_model=SearchEvidenceRead)
def get_search_evidence(evidence_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> SearchEvidenceRead:
    del current_user
    try:
        return SearchGatewayService(session).evidence(evidence_id)
    except SearchGatewayError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/admin/dialogue-lab/search/sources", response_model=list[SearchSourceRead])
def list_search_sources(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[SearchSourceRead]:
    del current_user
    return SearchGatewayService(session).list_sources()


@app.get("/admin/dialogue-lab/search/crawl-tasks", response_model=list[SearchCrawlTaskRead])
def list_search_crawl_tasks(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[SearchCrawlTaskRead]:
    del current_user
    return SearchGatewayService(session).list_crawl_tasks()


@app.post("/admin/dialogue-lab/search/crawl-tasks/run-due-dry-run", response_model=SearchCrawlDryRunRead)
def search_crawl_tasks_dry_run(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> SearchCrawlDryRunRead:
    del current_user
    return SearchGatewayService(session).run_due_dry_run()


@app.post("/admin/dialogue-lab/debug-sessions/{debug_id}/messages", response_model=DebugSendRead)
async def send_dialogue_debug_message(debug_id: str, request: DebugSendRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session), router: ProviderRouter = Depends(get_provider_router), knowledge_service: KnowledgeService = Depends(get_knowledge_service)) -> DebugSendRead:
    try:
        return await _debug_service(session, router, knowledge_service).send(debug_id, request.content, request.provider_override, request.model_override, request.raw_debug, current_user)
    except DialogueDebugError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/admin/dialogue-lab/qq-channel", response_model=DialogueLabQQChannelRead)
def get_dialogue_lab_qq_channel(
    current_user: User = Depends(dependencies.require_current_admin_user),
    qq_login: QQLoginService = Depends(dependencies.get_qq_login_service),
) -> DialogueLabQQChannelRead:
    del current_user
    broker_status = qq_login.status()
    return DialogueLabQQChannelRead(
        inbound_enabled=dependencies.settings.qq_channel_token is not None,
        outbound_enabled=dependencies.settings.qq_outbound_enabled,
        supported_message_types=["private_text", "group_text"],
        deduplication_enabled=True,
        runtime_control_available=broker_status.broker_state == "healthy",
    )


@app.get("/admin/dialogue-lab/qq-login", response_model=QQLoginStatusRead)
def get_dialogue_lab_qq_login(
    _: User = Depends(dependencies.require_current_admin_user),
    qq_login: QQLoginService = Depends(dependencies.get_qq_login_service),
) -> QQLoginStatusRead:
    return qq_login.status()


@app.get("/admin/dialogue-lab/qq-login/qr")
def get_dialogue_lab_qq_login_qr(
    _: User = Depends(dependencies.require_current_admin_user),
    qq_login: QQLoginService = Depends(dependencies.get_qq_login_service),
) -> Response:
    image = qq_login.qr_image()
    if image is None:
        raise HTTPException(status_code=404, detail="QR code unavailable")
    return Response(content=image, media_type="image/png", headers={"Cache-Control": "no-store, private", "Pragma": "no-cache"})


@app.get("/admin/dialogue-lab/qq-login/webui-token")
def get_dialogue_lab_qq_login_webui_token(
    _: User = Depends(dependencies.require_current_admin_user),
    qq_login: QQLoginService = Depends(dependencies.get_qq_login_service),
) -> dict[str, str]:
    token = qq_login.webui_token()
    if token is None:
        raise HTTPException(status_code=404, detail="NapCat WebUI unavailable")
    return {"token": token}


def _qq_login_action(action: QQLoginAction, request: QQLoginActionRequest, current_user: User, qq_login: QQLoginService) -> QQLoginActionRead:
    try:
        return qq_login.action(current_user, action, request)
    except QQLoginError as exc:
        raise HTTPException(status_code=503, detail="QQ login broker unavailable") from exc


@app.post("/admin/dialogue-lab/qq-login/{action}", response_model=QQLoginActionRead)
def execute_dialogue_lab_qq_login_action(
    action: QQLoginAction,
    request: QQLoginActionRequest,
    current_user: User = Depends(dependencies.require_current_admin_user),
    qq_login: QQLoginService = Depends(dependencies.get_qq_login_service),
) -> QQLoginActionRead:
    return _qq_login_action(action, request, current_user, qq_login)


@app.get("/admin/dialogue-lab/traces", response_model=list[AdminTraceRead])
def get_dialogue_lab_traces(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminTraceRead]:
    return get_admin_traces(current_user, session)


def _card_error(error: Exception) -> HTTPException:
    return HTTPException(status_code=404 if isinstance(error, CharacterCardNotFoundError) else 422, detail=str(error))


@app.get("/admin/dialogue-lab/cards", response_model=list[CharacterCardRead])
def list_character_cards(search: str | None = None, provider: str | None = None, model: str | None = None, status: str | None = None, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[CharacterCardRead]:
    del current_user
    service = CharacterCardService(session)
    return [service.to_read(card) for card in service.list(search=search, provider=provider, model=model, status=status)]


@app.get("/admin/dialogue-lab/cards/{card_id}", response_model=CharacterCardDetailRead)
def get_character_card(card_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardDetailRead:
    del current_user
    service = CharacterCardService(session)
    try:
        card = service.get(card_id)
    except CharacterCardNotFoundError as error:
        raise _card_error(error) from error
    return CharacterCardDetailRead(card=service.to_read(card), revisions=service.revisions(card))


@app.post("/admin/dialogue-lab/cards", response_model=CharacterCardRead, status_code=201)
def create_character_card(request: CharacterCardWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardRead:
    service = CharacterCardService(session)
    try:
        card = service.create(request, current_user)
    except CharacterCardValidationError as error:
        raise _card_error(error) from error
    session.commit()
    return service.to_read(card)


@app.patch("/admin/dialogue-lab/cards/{card_id}", response_model=CharacterCardRead)
def update_character_card(card_id: str, request: CharacterCardPatch, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardRead:
    service = CharacterCardService(session)
    try:
        card = service.update(card_id, request, current_user)
    except (CharacterCardNotFoundError, CharacterCardValidationError) as error:
        raise _card_error(error) from error
    session.commit()
    return service.to_read(card)


@app.delete("/admin/dialogue-lab/cards/{card_id}", response_model=CharacterCardRead)
def archive_character_card(card_id: str, request: ConfirmRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardRead:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="explicit confirm is required")
    service = CharacterCardService(session)
    try:
        card = service.archive(card_id, current_user, request.note)
    except CharacterCardNotFoundError as error:
        raise _card_error(error) from error
    session.commit()
    return service.to_read(card)


@app.post("/admin/dialogue-lab/cards/{card_id}/publish", response_model=CharacterCardRead)
def publish_character_card(card_id: str, request: ConfirmRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardRead:
    if not request.confirm: raise HTTPException(status_code=422, detail="explicit confirm is required")
    service = CharacterCardService(session)
    try: card = service.publish(card_id, current_user, request.note)
    except (CharacterCardNotFoundError, CharacterCardValidationError) as error: raise _card_error(error) from error
    session.commit(); return service.to_read(card)


@app.post("/admin/dialogue-lab/cards/{card_id}/rollback", response_model=CharacterCardRead)
def rollback_character_card(card_id: str, request: RollbackRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardRead:
    if not request.confirm: raise HTTPException(status_code=422, detail="explicit confirm is required")
    service = CharacterCardService(session)
    try: card = service.rollback(card_id, request.revision_number, current_user, request.note)
    except (CharacterCardNotFoundError, CharacterCardValidationError) as error: raise _card_error(error) from error
    session.commit(); return service.to_read(card)


@app.post("/admin/dialogue-lab/cards/import-ccv3", response_model=CharacterCardRead, status_code=201)
def import_ccv3_card(request: CCv3ImportRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterCardRead:
    service = CharacterCardService(session)
    try: card = service.import_ccv3(request.card, current_user)
    except CharacterCardValidationError as error: raise _card_error(error) from error
    session.commit(); return service.to_read(card)


@app.get("/admin/dialogue-lab/cards/{card_id}/export-ccv3")
def export_ccv3_card(card_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> dict:
    del current_user
    service = CharacterCardService(session)
    try: return service.export_ccv3(service.get(card_id))
    except CharacterCardNotFoundError as error: raise _card_error(error) from error


@app.get("/admin/dialogue-lab/card-bindings", response_model=list[CharacterScopeBindingRead])
def list_card_bindings(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[CharacterScopeBindingRead]:
    del current_user
    service = CharacterCardService(session)
    return [service.binding_read(binding) for binding in session.scalars(select(CharacterScopeBinding).order_by(CharacterScopeBinding.updated_at.desc()))]


def _bind_card(scope: str, binding_type: str, target_id: str | None, request: CharacterScopeBindingWrite, current_user: User, session: Session) -> CharacterScopeBindingRead:
    service = CharacterCardService(session)
    try: binding = service.bind(scope=scope, binding_type=binding_type, target_id=target_id, card_id=request.card_id, active_session_id=request.active_session_id, actor=current_user)
    except (CharacterCardNotFoundError, CharacterCardValidationError) as error: raise _card_error(error) from error
    session.commit(); return service.binding_read(binding)


@app.post("/admin/dialogue-lab/card-bindings/debug-default", response_model=CharacterScopeBindingRead)
def bind_debug_default(request: CharacterScopeBindingWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterScopeBindingRead:
    return _bind_card("web-debug", "web-debug", None, request, current_user, session)


@app.post("/admin/dialogue-lab/card-bindings/bot-default", response_model=CharacterScopeBindingRead)
def bind_bot_default(request: CharacterScopeBindingWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterScopeBindingRead:
    return _bind_card("bot-default", "bot-default", None, request, current_user, session)


@app.post("/admin/dialogue-lab/card-bindings/qq-default", response_model=CharacterScopeBindingRead)
def bind_qq_default(request: CharacterScopeBindingWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterScopeBindingRead:
    return _bind_card("qq-default", "qq-default", None, request, current_user, session)


@app.post("/admin/dialogue-lab/card-bindings/group", response_model=CharacterScopeBindingRead)
def bind_group_card(request: CharacterGroupBindingWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> CharacterScopeBindingRead:
    return _bind_card(f"qq-group:{request.group_id}", "qq-group", request.group_id, request, current_user, session)


def _config_error(error: ConfigError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


@app.get("/admin/dialogue-lab/shared-config", response_model=SharedConfigRead)
def get_shared_config(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> SharedConfigRead:
    del current_user; service = SharedConfigService(session); result = service.read_shared(); session.commit(); return result


@app.patch("/admin/dialogue-lab/shared-config", response_model=SharedConfigRead)
def patch_shared_config(request: SharedConfigPatch, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> SharedConfigRead:
    service = SharedConfigService(session); result = service.update_shared(request, current_user); session.commit(); return service.read_shared(result)


@app.get("/admin/dialogue-lab/provider-profiles", response_model=list[ProfileRead])
def list_provider_profiles(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[ProfileRead]:
    del current_user; service = SharedConfigService(session); service.shared(); session.commit(); return service.profiles()


@app.post("/admin/dialogue-lab/provider-profiles", response_model=ProfileRead, status_code=201)
def create_provider_profile(request: ProfileWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ProfileRead:
    service = SharedConfigService(session)
    try: result = service.create_profile(request, current_user)
    except ConfigError as error: raise _config_error(error) from error
    session.commit(); return service.read_profile(result)


@app.post("/admin/dialogue-lab/provider-profiles/{profile_id}/copy", response_model=ProfileRead, status_code=201)
def copy_provider_profile(profile_id: str, request: ProfileWrite, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ProfileRead:
    service = SharedConfigService(session)
    try: result = service.copy_profile(profile_id, request, current_user)
    except ConfigError as error: raise _config_error(error) from error
    session.commit(); return service.read_profile(result)


@app.patch("/admin/dialogue-lab/provider-profiles/{profile_id}", response_model=ProfileRead)
def patch_provider_profile(profile_id: str, request: ProfilePatch, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ProfileRead:
    service=SharedConfigService(session)
    try: result=service.update_profile(profile_id, request, current_user)
    except ConfigError as error: raise _config_error(error) from error
    session.commit(); return service.read_profile(result)


@app.post("/admin/dialogue-lab/provider-profiles/{profile_id}/activate", response_model=ProfileRead)
def activate_provider_profile(profile_id: str, request: ConfirmRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ProfileRead:
    if not request.confirm: raise HTTPException(status_code=422, detail="explicit confirm is required")
    service=SharedConfigService(session)
    try: result=service.activate(profile_id,current_user)
    except ConfigError as error: raise _config_error(error) from error
    session.commit(); return service.read_profile(result)


@app.post("/admin/dialogue-lab/provider-profiles/{profile_id}/archive", response_model=ProfileRead)
def archive_provider_profile(profile_id: str, request: ConfirmRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ProfileRead:
    if not request.confirm: raise HTTPException(status_code=422, detail="explicit confirm is required")
    service=SharedConfigService(session)
    try: result=service.archive(profile_id,current_user)
    except ConfigError as error: raise _config_error(error) from error
    session.commit(); return service.read_profile(result)


@app.get("/admin/dialogue-lab/provider-profiles/{profile_id}/providers", response_model=list[ProviderConfigRead])
def list_provider_configs(profile_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[ProviderConfigRead]:
    del current_user
    try: return SharedConfigService(session).configs(profile_id)
    except ConfigError as error: raise HTTPException(status_code=404, detail=str(error)) from error


@app.patch("/admin/dialogue-lab/provider-profiles/{profile_id}/providers/{provider_id}", response_model=ProviderConfigRead)
def patch_provider_config(profile_id: str, provider_id: str, request: ProviderConfigPatch, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ProviderConfigRead:
    service=SharedConfigService(session)
    try: result=service.update_config(profile_id,provider_id,request,current_user)
    except ConfigError as error: raise _config_error(error) from error
    session.commit(); return service.read_config(result)


@app.get("/admin/dialogue-lab/runtime-config/resolve")
def resolve_runtime_config(card_id: str | None = None, scope: str | None = None, session_id: str | None = None, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> dict:
    del current_user, scope, session_id; return SharedConfigService(session).resolve(card_id)


def _local_model_error(error: Exception) -> HTTPException:
    return HTTPException(status_code=404 if isinstance(error, LocalModelNotFoundError) else 422, detail=str(error))


@app.get("/admin/local-model/overview", response_model=LocalModelOverviewRead)
def local_model_overview(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> LocalModelOverviewRead:
    del current_user
    return LocalModelService(session).overview()


@app.get("/admin/local-model/workers", response_model=list[WorkerRead])
def local_model_workers(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[WorkerRead]:
    del current_user
    return LocalModelService(session).workers()


@app.post("/admin/local-model/workers/{worker_id}/enable", response_model=WorkerRead)
def enable_local_model_worker(worker_id: UUID, request: WorkerToggle, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> WorkerRead:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="explicit confirm is required")
    try:
        result = LocalModelService(session).set_worker_enabled(worker_id, True, current_user)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.post("/admin/local-model/workers/{worker_id}/disable", response_model=WorkerRead)
def disable_local_model_worker(worker_id: UUID, request: WorkerToggle, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> WorkerRead:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="explicit confirm is required")
    try:
        result = LocalModelService(session).set_worker_enabled(worker_id, False, current_user)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.get("/admin/local-model/datasets", response_model=list[DatasetRead])
def list_local_model_datasets(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[DatasetRead]:
    del current_user
    return LocalModelService(session).datasets()


@app.post("/admin/local-model/datasets/validate", response_model=DatasetValidationRead)
def validate_local_model_dataset_draft(request: DatasetValidateRequest, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> DatasetValidationRead:
    del current_user
    return LocalModelService(session).validate_jsonl(request.jsonl_content, request.dataset_type)


@app.post("/admin/local-model/datasets", response_model=DatasetRead, status_code=201)
def create_local_model_dataset(request: DatasetCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> DatasetRead:
    try:
        result = LocalModelService(session).create_dataset(request, current_user)
    except LocalModelValidationError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.post("/admin/local-model/datasets/{dataset_id}/validate", response_model=DatasetValidationRead)
def validate_local_model_dataset(dataset_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> DatasetValidationRead:
    del current_user
    try:
        return LocalModelService(session).dataset(dataset_id).validation
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error


@app.post("/admin/local-model/datasets/{dataset_id}/export", response_model=DatasetRead)
def export_local_model_dataset(dataset_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> DatasetRead:
    try:
        result = LocalModelService(session).dataset(dataset_id)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    LocalModelService(session)._audit(current_user, "local_model.dataset.export", dataset_id)
    session.commit()
    return result


@app.get("/admin/local-model/datasets/{dataset_id}/preview", response_model=DatasetDetailRead)
def preview_local_model_dataset(dataset_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> DatasetDetailRead:
    del current_user
    try:
        return LocalModelService(session).dataset(dataset_id)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error


@app.get("/admin/local-model/datasets/{dataset_id}", response_model=DatasetDetailRead)
def get_local_model_dataset(dataset_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> DatasetDetailRead:
    return preview_local_model_dataset(dataset_id, current_user, session)


@app.get("/admin/local-model/training-jobs", response_model=list[TrainingJobRead])
def list_local_model_training_jobs(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[TrainingJobRead]:
    del current_user
    return LocalModelService(session).training_jobs()


@app.post("/admin/local-model/training-jobs", response_model=TrainingJobRead, status_code=201)
def create_local_model_training_job(request: TrainingJobCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = LocalModelService(session).create_training_job(request, current_user)
    except (LocalModelNotFoundError, LocalModelValidationError) as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.get("/admin/local-model/training-jobs/{job_id}", response_model=TrainingJobRead)
def get_local_model_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    del current_user
    try:
        return LocalModelService(session).training_job(job_id)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error


@app.post("/admin/local-model/training-jobs/{job_id}/cancel", response_model=TrainingJobRead)
def cancel_local_model_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = LocalModelService(session).cancel_training_job(job_id, current_user)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.post("/admin/local-model/training-jobs/{job_id}/advance-mock", response_model=TrainingJobRead)
def advance_mock_local_model_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = LocalModelService(session).advance_mock_training(job_id, current_user)
    except (LocalModelNotFoundError, LocalModelValidationError) as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.get("/admin/local-model/eval-runs", response_model=list[EvalRunRead])
def list_local_model_eval_runs(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[EvalRunRead]:
    del current_user
    return LocalModelService(session).eval_runs()


@app.post("/admin/local-model/eval-runs", response_model=EvalRunRead, status_code=201)
def create_local_model_eval_run(request: EvalRunCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> EvalRunRead:
    try:
        result = LocalModelService(session).create_eval_run(request, current_user)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.get("/admin/local-model/model-versions", response_model=list[ModelVersionRead])
def list_local_model_versions(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[ModelVersionRead]:
    del current_user
    return LocalModelService(session).model_versions()


@app.post("/admin/local-model/model-versions", response_model=ModelVersionRead, status_code=201)
def create_local_model_version(request: ModelVersionCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ModelVersionRead:
    result = LocalModelService(session).create_model_version(request, current_user)
    session.commit()
    return result


@app.post("/admin/local-model/model-versions/{model_id}/mark-candidate", response_model=ModelVersionRead)
def mark_local_model_candidate(model_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ModelVersionRead:
    try:
        result = LocalModelService(session).mark_candidate(model_id, current_user)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.post("/admin/local-model/model-versions/{model_id}/archive", response_model=ModelVersionRead)
def archive_local_model_version(model_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ModelVersionRead:
    try:
        result = LocalModelService(session).archive_model(model_id, current_user)
    except LocalModelNotFoundError as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.post("/admin/local-model/playground/chat", response_model=PlaygroundChatRead)
def local_model_playground_chat(request: PlaygroundChatCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> PlaygroundChatRead:
    del current_user
    return LocalModelService(session).playground(request)


@app.get("/admin/workers", response_model=list[AdminWorkerRead])
def get_admin_workers(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminWorkerRead]:
    del current_user
    return [
        AdminWorkerRead(
            worker_id=worker.worker_id,
            status=worker.status.value,
            effective_status=worker.effective_status.value,
            capabilities=[capability.value for capability in worker.capabilities],
            loaded_model=worker.loaded_model,
            last_heartbeat_at=worker.last_heartbeat_at,
            last_seen_at=worker.last_seen_at,
        )
        for worker in WorkerRegistryService(session).list()
    ]


@app.get("/admin/provider", response_model=AdminProviderRead)
async def get_admin_provider(current_user: User = Depends(dependencies.require_current_admin_user)) -> AdminProviderRead:
    del current_user
    return await _admin_provider_projection()


@app.get("/admin/knowledge", response_model=list[AdminKnowledgeRead])
def get_admin_knowledge(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminKnowledgeRead]:
    del current_user
    documents = session.scalars(select(KnowledgeDocument).order_by(KnowledgeDocument.updated_at.desc()).limit(20)).all()
    return [
        AdminKnowledgeRead(
            id=document.id,
            source_uri=document.source_uri,

            version=document.version,
            is_active=document.is_active,
            chunk_count=int(

                session.scalar(select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
                or 0
            ),
            preview=_preview(document.content),
            created_at=document.created_at,
            updated_at=document.updated_at,
        )
        for document in documents
    ]


@app.get("/admin/memory", response_model=list[AdminMemoryRead])

def get_admin_memory(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminMemoryRead]:
    del current_user
    records = session.scalars(select(MemoryAtomRecord).order_by(MemoryAtomRecord.updated_at.desc()).limit(20)).all()
    return [
        AdminMemoryRead(
            id=record.id,

            type=record.type,
            scope=record.scope,
            confirmed=record.confirmed,
            preview=_preview(record.content),
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        for record in records
    ]


@app.get("/admin/persona", response_model=list[AdminPersonaRead])

def get_admin_persona(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminPersonaRead]:
    del current_user
    records = session.scalars(select(PersonaVersion).order_by(PersonaVersion.updated_at.desc()).limit(20)).all()
    return [
        AdminPersonaRead(
            id=record.id,
            persona_id=record.persona_id,
            display_name=record.display_name,
            version=record.version,
            is_active=record.is_active,
            created_at=record.created_at,

            updated_at=record.updated_at,
        )
        for record in records
    ]


@app.get("/admin/sessions", response_model=list[AdminSessionRead])
def get_admin_sessions(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminSessionRead]:
    del current_user
    records = session.scalars(select(SessionRecord).order_by(SessionRecord.updated_at.desc()).limit(20)).all()
    result: list[AdminSessionRead] = []

    for record in records:
        owner = session.get(User, record.owner_user_id) if record.owner_user_id is not None else None
        last_message = session.scalar(
            select(Message).where(Message.session_id == record.id).order_by(Message.created_at.desc()).limit(1)
        )
        result.append(
            AdminSessionRead(
                id=record.id,
                channel=record.channel,
                owner_user_id=record.owner_user_id,
                owner_display_name=owner.display_name if owner is not None else None,
                title=record.title,
                message_count=int(
                    session.scalar(select(func.count()).select_from(Message).where(Message.session_id == record.id)) or 0
                ),
                last_message_preview=_preview(last_message.content) if last_message is not None else None,
                updated_at=record.updated_at,

            )
        )
    return result


@app.get("/admin/traces", response_model=list[AdminTraceRead])
def get_admin_traces(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminTraceRead]:
    del current_user
    timing_keys = {
        "latency_ms",
        "total_chat_ms",
        "total_provider_ms",
        "local_worker_selection_ms",
        "knowledge_retrieval_ms",
        "context_build_ms",
    }
    records = session.scalars(select(InteractionTrace).order_by(InteractionTrace.created_at.desc()).limit(20)).all()
    result: list[AdminTraceRead] = []
    for record in records:
        payload = record.payload if isinstance(record.payload, dict) else {}
        raw_timing = payload.get("timing", {})
        timing = {
            key: value
            for key, value in raw_timing.items()
            if key in timing_keys and isinstance(value, (int, float, type(None)))
        } if isinstance(raw_timing, dict) else {}
        if "latency_ms" in payload and isinstance(payload["latency_ms"], (int, float)):
            timing.setdefault("latency_ms", payload["latency_ms"])
        result.append(
            AdminTraceRead(
                id=record.id,
                provider=payload.get("provider") if isinstance(payload.get("provider"), str) else None,
                final_provider=payload.get("final_provider") if isinstance(payload.get("final_provider"), str) else None,
                runtime_mode=payload.get("runtime_mode") if isinstance(payload.get("runtime_mode"), str) else None,
                fallback_attempted=payload.get("fallback_attempted") is True,
                timing=timing,
                created_at=record.created_at,
            )
        )
    return result


@app.post("/user/sessions/{session_id}/messages", response_model=UserChatMessageResult)
async def send_user_session_message(
    session_id: str,
    request: UserChatMessageCreate,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
    router: ProviderRouter = Depends(get_provider_router),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
) -> UserChatMessageResult:
    record = _owned_session(session_id, current_user, session)
    try:
        result = await ChatService(session, router, knowledge_service).chat(
            ChatRequest(
                channel="web",
                session_id=session_id,
                user_id=str(current_user.id),
                text=request.content,
                metadata=request.metadata,
            )
        )
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if record.title is None:
        record.title = " ".join(request.content.split())[:40]
    record.updated_at = datetime.now(UTC)
    session.commit()
    messages = session.scalars(
        select(Message)
        .where(Message.session_id == session_id, Message.trace_id == result.trace_id)
        .order_by(Message.created_at, Message.id)
    ).all()
    user_message = next((message for message in messages if message.role == "user"), None)
    assistant_message = next((message for message in messages if message.role == "assistant"), None)
    if user_message is None or assistant_message is None:
        raise HTTPException(status_code=500, detail="Chat persistence failed")
    return UserChatMessageResult(
        session_id=session_id,
        user_message=UserMessageRead.model_validate(user_message),
        assistant_message=UserMessageRead.model_validate(assistant_message),
        trace_id=result.trace_id,
        provider=result.provider,
        runtime_mode=result.runtime_mode,
    )


@app.get("/api/personas/{persona_id}/active", response_model=PersonaVersionRead)
def get_active_persona(persona_id: str, session: Session = Depends(get_session)) -> PersonaVersionRead:
    persona = PersonaRepository(session).get_active(persona_id)
    if persona is None:
        raise HTTPException(status_code=404, detail="Active persona not found")
    return PersonaVersionRead.model_validate(persona)


@app.post("/api/memory/search", response_model=list[MemoryAtom])
def search_memory(request: MemorySearchRequest, session: Session = Depends(get_session)) -> list[MemoryAtom]:
    return MemoryService(session).search(request)


@app.post("/api/memory/candidates", response_model=MemoryAtom, status_code=201)
def create_memory_candidate(
    candidate: MemoryCandidateCreate, session: Session = Depends(get_session)
) -> MemoryAtom:
    memory = MemoryService(session).create_candidate(candidate)
    session.commit()
    return memory


@app.post("/api/memory/{memory_id}/confirm", response_model=MemoryAtom)
def confirm_memory(memory_id: str, session: Session = Depends(get_session)) -> MemoryAtom:
    try:
        memory = MemoryService(session).confirm(UUID(memory_id))
    except (MemoryNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="Memory not found") from None
    session.commit()
    return memory


@app.post("/api/memory/{memory_id}/supersede", response_model=MemoryAtom, status_code=201)
def supersede_memory(
    memory_id: str,
    replacement: MemorySupersedeRequest,
    session: Session = Depends(get_session),
) -> MemoryAtom:
    try:
        memory = MemoryService(session).supersede(UUID(memory_id), replacement)
    except (MemoryNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="Memory not found") from None
    session.commit()
    return memory


@app.get("/api/memory/subject/{subject_id}", response_model=list[MemoryAtom])
def get_subject_memory(subject_id: str, session: Session = Depends(get_session)) -> list[MemoryAtom]:
    return MemoryService(session).by_subject(subject_id)


@app.post("/api/chat", response_model=ChatResult)
async def chat(
    request: ChatRequest,
    session: Session = Depends(get_session),
    router: ProviderRouter = Depends(get_provider_router),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
) -> ChatResult:
    try:
        return await ChatService(session, router, knowledge_service).chat(request)
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/knowledge/documents", response_model=KnowledgeDocumentRead, status_code=201)
async def ingest_knowledge_document(
    request: KnowledgeDocumentCreate, knowledge: KnowledgeService = Depends(get_knowledge_service)
) -> KnowledgeDocumentRead:
    document = await knowledge.aingest(request)
    knowledge.session.commit()
    return document


@app.post("/api/knowledge/reindex/{document_id}", response_model=KnowledgeDocumentRead)
async def reindex_knowledge_document(
    document_id: UUID, knowledge: KnowledgeService = Depends(get_knowledge_service)
) -> KnowledgeDocumentRead:
    try:
        document = await knowledge.areindex(document_id)
    except KnowledgeNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge document not found") from None
    knowledge.session.commit()
    return document


@app.get("/api/knowledge/search", response_model=KnowledgeSearchResponse)
async def search_knowledge(
    q: str, limit: int = Query(default=5, ge=1, le=20), knowledge: KnowledgeService = Depends(get_knowledge_service)
) -> KnowledgeSearchResponse:
    return KnowledgeSearchResponse(chunks=await knowledge.asearch(q, limit))


@app.delete("/api/knowledge/documents/{document_id}", status_code=204)
def delete_knowledge_document(
    document_id: UUID, knowledge: KnowledgeService = Depends(get_knowledge_service)
) -> Response:
    try:
        knowledge.delete(document_id)
    except KnowledgeNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge document not found") from None
    knowledge.session.commit()
    return Response(status_code=204)


@app.post("/api/workers/register", response_model=WorkerRegisterResponse)
def register_worker(
    request: WorkerRegisterRequest, session: Session = Depends(get_session)
) -> WorkerRegisterResponse:
    server_time = datetime.now(UTC)
    worker = WorkerRegistryService(session).register(request, server_time)
    session.commit()
    return WorkerRegisterResponse(
        worker=worker,
        heartbeat_interval_seconds=dependencies.settings.worker_heartbeat_timeout_seconds // 3,
        server_time=server_time,
    )


@app.post("/api/workers/{worker_id}/heartbeat", response_model=WorkerHeartbeatResponse)
def heartbeat_worker(
    worker_id: str,
    request: WorkerHeartbeatRequest,
    session: Session = Depends(get_session),
) -> WorkerHeartbeatResponse:
    try:
        worker = WorkerRegistryService(session).heartbeat(worker_id, request)
    except WorkerNotFoundError:
        raise HTTPException(status_code=404, detail="Worker not found") from None
    session.commit()
    return WorkerHeartbeatResponse(
        worker=worker,
        heartbeat_interval_seconds=dependencies.settings.worker_heartbeat_timeout_seconds // 3,
        server_time=datetime.now(UTC),
    )


@app.get("/api/workers", response_model=list[WorkerInfo])
def list_workers(session: Session = Depends(get_session)) -> list[WorkerInfo]:
    return WorkerRegistryService(session).list()


@app.get("/api/workers/{worker_id}", response_model=WorkerInfo)
def get_worker(worker_id: str, session: Session = Depends(get_session)) -> WorkerInfo:
    try:
        return WorkerRegistryService(session).get(worker_id)
    except WorkerNotFoundError:
        raise HTTPException(status_code=404, detail="Worker not found") from None


@app.post("/api/inference/jobs/claim", response_model=InferenceJobClaim)
def claim_inference_job(
    request: InferenceJobClaimRequest, session: Session = Depends(get_session)
) -> InferenceJobClaim | Response:
    try:
        worker = WorkerRegistryService(session).get(request.worker_id)
    except WorkerNotFoundError:
        return Response(status_code=204)
    if (
        worker.effective_status.value != "ONLINE"
        or WorkerCapability.LLM_INFERENCE not in worker.capabilities
        or worker.loaded_model is None
    ):
        return Response(status_code=204)
    job = InferenceJobService(session).claim(request.worker_id)
    if job is None:
        session.commit()
        return Response(status_code=204)
    session.commit()
    return job


@app.post("/api/inference/jobs/{job_id}/complete", response_model=InferenceJobInfo)
def complete_inference_job(
    job_id: UUID, request: InferenceJobCompleteRequest, session: Session = Depends(get_session)
) -> InferenceJobInfo:
    try:
        job = InferenceJobService(session).complete(job_id, request)
    except InferenceJobNotFoundError:
        raise HTTPException(status_code=404, detail="Inference job not found") from None
    except InferenceJobLeaseError:
        raise HTTPException(status_code=409, detail="Inference job lease is invalid") from None
    session.commit()
    return job


@app.post("/api/inference/jobs/{job_id}/fail", response_model=InferenceJobInfo)
def fail_inference_job(
    job_id: UUID, request: InferenceJobFailRequest, session: Session = Depends(get_session)
) -> InferenceJobInfo:
    try:
        job = InferenceJobService(session).fail(job_id, request)
    except InferenceJobNotFoundError:
        raise HTTPException(status_code=404, detail="Inference job not found") from None
    except InferenceJobLeaseError:
        raise HTTPException(status_code=409, detail="Inference job lease is invalid") from None
    session.commit()
    return job
