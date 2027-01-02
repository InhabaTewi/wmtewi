import logging
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from difflib import unified_diff
from hashlib import sha256
from typing import Literal, get_args
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import case, func, not_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.control_api import dependencies, web_models
from packages.providers.base import ProviderError, ProviderTimeoutError
from packages.auth import PASSWORD_ALGORITHM, create_auth_session, verify_password
from apps.control_api.dependencies import get_knowledge_service, get_provider_router, get_qq_outbound_sender, get_session
from packages.channels import QQChannelService, QQOutboundSender, onebot_to_channel_message
from packages.channels.qq import OneBotAdaptation, QQRateLimitError, cancel_onebot_recalled_event
from packages.channels.qq_batch import QQBatcher
from packages.channels.qq_rules import (
    buffer_counts,
    buffer_inbound,
    claim_buffered,
    evaluate_group_rules,
    finish_buffered,
    pending_follow_up,
    recall_buffered,
    recalled_before_arrival,
    record_trace,
    remember_early_recall,
    stale_buffered_batches,
)
from packages.channels.qq_identity import (
    QQBindingError,
    accept_qq_binding_code,
    binding_challenge_status,
    confirm_qq_binding,
    create_qq_binding_challenge,
    current_qq_binding,
    mask_qq_subject,
    revoke_qq_binding,
)
from packages.channels.qq_policy import (
    QQPolicyError,
    effective_batch_settings,
    get_qq_runtime_policy,
    list_qq_group_policies,
    put_qq_group_policy,
    read_qq_group_policy,
    read_qq_runtime_policy,
    update_qq_runtime_policy,
)
from packages.chat.service import ChatService
from packages.inference_jobs.service import EXACT_ONLY_JOB_TYPE, InferenceJobLeaseError, InferenceJobNotFoundError, InferenceJobService
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService
from packages.knowledge.maintenance import GTEGateUnavailable, GTEMaintenanceError
from packages.local_model.service import LocalModelNotFoundError, LocalModelService, LocalModelValidationError
from packages.operations.provider_diagnostic import probe_cloud_provider
from packages.operations.alerts import AlertNotFoundError, AlertService
from packages.operations.journal_index import UNIT as JOURNAL_UNIT, open_reader
from packages.local_model.training_service import (
    TrainingLeaseError, TrainingNotFoundError, TrainingOrchestrationService, TrainingValidationError,
)
from packages.schemas.training import (
    AdapterArtifactRead, AdapterRegisterRequest, CanaryAuthorizeRequest, RealTrainingJobCreate,
    TrainingCompleteRequest, TrainingFailRequest, TrainingJobClaim, TrainingMetricRead,
    TrainingProgressRequest, TrainingStartRequest,
)
from packages.schemas.training_steps import MAX_TRAINING_STEPS
from packages.schemas.inference import InferenceErrorCode
from packages.memory.service import MemoryNotFoundError, MemoryService
from packages.memory.workspace import MemoryWorkspaceFilters, MemoryWorkspaceService
from packages.memory.workspace_edit import MemoryWorkspaceConflictError, MemoryWorkspaceEditError, MemoryWorkspaceEditService, MemoryWorkspaceNotFoundError
from packages.persona.repository import PersonaRepository
from packages.persona.review import persona_content_sha256
from packages.auth import PASSWORD_ALGORITHM, create_auth_session, hash_password, verify_password
from packages.persistence.models import (
    AuthSession,
    ChannelEvent,
    QQEventTrace,
    EvalCaseResult,
    EvalManualReview,
    EvalRun,
    InferenceJob,
    InteractionTrace,
    KnowledgeChunk,
    KnowledgeDocument,
    MemoryAtomRecord,
    MemoryLink,
    Message,
    PersonaVersion,
    PersonaReviewEvent,
    SessionRecord,
    TrainingJob,
    User,
    AdminOperationAuditEvent,
    OperationsAlert,
    OperationsAlertEvent,
    UserManagementAuditEvent,
    UserPasswordCredential,
    WorkerControlTask,
    WorkerNode,
    WorkerTelemetrySample,
)
from packages.persistence.ordering import message_order_asc, message_order_desc
from packages.providers import ProviderRouter, ProviderUnavailableError
from packages.schemas.admin import (
    AdminKnowledgeRead,
    AdminEvaluationCaseRead,
    AdminEvaluationRecordRead,
    AdminEvaluationReviewRead,
    AdminEvaluationReviewWrite,
    AdminMemoryRead,
    AdminOverviewRead,
    AdminOperationEventRead,
    AdminPersonaComparisonRead,
    AdminPersonaRead,
    AdminPersonaReviewRead,
    AdminPersonaReviewWrite,
    AdminProviderDiagnosticRead,
    AdminProviderRead,
    ProviderDiagnosticCategory,
    OperationsAlertRead,
    OperationsAlertEventRead,
    AdminSessionRead,
    AdminTraceRead,
    AdminTimelineEventRead,
    AdminWorkerRead,
    AdminWorkerTelemetryHistoryRead,
    AdminWorkerTelemetrySampleRead,
    AdminJournalEventRead,
    AdminJournalIndexRead,
    AdminJournalSourceRead,
    AdminJobObservationRead,
    AdminWorkerJobRead,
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
from packages.schemas.chat import CancelGenerationRequest, CancelGenerationResult, ChatRequest, ChatResult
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
from packages.schemas.qq_management import (
    QQBindingChallengeCreated,
    QQBindingChallengeStatus,
    QQBindingConfirmRequest,
    QQBindingRead,
    QQBufferRecoveryRead,
    QQChannelEventRead,
    QQEventTraceRead,
    QQGroupPolicyRead,
    QQGroupPolicyWrite,
    QQRuntimePolicyPatch,
    QQRuntimePolicyRead,
    QQSimulationRead,
    QQSimulationRequest,
    QQTransportStatusRead,
)
from packages.schemas.user import (
    AuthTokenRead,
    ChangeOwnPassword,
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
    WorkerControlTaskCreate,
    WorkerControlTaskDispatch,
    WorkerControlTaskRead,
    WorkerControlTaskResultRequest,
)
from packages.worker_nodes.service import TELEMETRY_RETENTION, WorkerNotFoundError, WorkerRegistryService
from packages.worker_nodes.control import (
    WorkerControlConfirmationError,
    WorkerControlConflictError,
    WorkerControlTaskService,
    task_read,
)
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
from apps.control_api.isolated_control import router as isolated_control_router
from apps.control_api.r12c13_identity import router as r12c13_identity_router
from apps.control_api.r12c13_requests import router as r12c13_requests_router
from apps.control_api.r12c16_knowledge import router as r12c16_knowledge_router
from apps.control_api.personal_memory import router as personal_memory_router
from apps.control_api.model_routing import router as model_routing_router
from packages.providers.managed_chat import ManagedChatRouter
from packages.providers.model_ledger import ModelRoutingError, lock_chat_session, lock_writes
from apps.control_api.personal_knowledge import router as personal_knowledge_router, source_router
from apps.control_api.personal_work import lifespan as personal_work_lifespan, router as personal_work_router
from apps.control_api.reviews import (
    get_review_candidate_generator,
    router as r12_review_router,
)
from packages.reviews.generation import ReviewCandidateGenerator
from packages.reviews.service import (
    ReviewError,
    generate_review_candidates,
    ingest_onebot_event,
    resolve_review_mode,
)

configure_production_graph_runtime()
app = FastAPI(title="Inaba AI Control API", version="0.1.0", lifespan=personal_work_lifespan)
qq_batcher = QQBatcher()
logger = logging.getLogger(__name__)


@app.exception_handler(GTEMaintenanceError)
async def gte_maintenance_error(_: Request, __: GTEMaintenanceError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "GTE_MAINTENANCE"})


@app.exception_handler(GTEGateUnavailable)
async def gte_gate_unavailable(_: Request, __: GTEGateUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "GTE_GATE_UNAVAILABLE"})


app.include_router(web_models.router)
app.include_router(model_routing_router)
app.include_router(isolated_control_router)
app.include_router(r12c13_identity_router)
app.include_router(r12c13_requests_router)
app.include_router(r12c16_knowledge_router)
app.include_router(personal_memory_router)
app.include_router(personal_knowledge_router)
app.include_router(source_router)
app.include_router(personal_work_router)
app.include_router(r12_review_router)
ANONYMOUS_PATHS = {"/health", "/health/live", "/health/ready", "/health/capabilities"}
PROTECTED_PATH_PREFIX = "/api/"


@app.exception_handler(RequestValidationError)
async def redact_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": [{key: item[key] for key in ("loc", "msg", "type") if key in item} for item in error.errors()]})


@app.middleware("http")
async def require_service_authentication(request: Request, call_next):
    path = request.url.path
    if not path.startswith(PROTECTED_PATH_PREFIX):
        return await call_next(request)
    worker_route = any(path == prefix or path.startswith(prefix + "/") for prefix in ("/api/workers", "/api/inference/jobs", "/api/training/jobs"))
    if path == "/api/knowledge/collections" or path.startswith("/api/knowledge/collections/"):
        return await call_next(request)
    authorization = request.headers.get("Authorization")
    if worker_route:
        authorized = dependencies.is_valid_worker_request(authorization)
    else:
        authorized = dependencies.is_valid_service_authorization(authorization)
    if not authorized:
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
    return JSONResponse(status_code=200 if report["status"] == "ready" else 503, content=report)


@app.get("/health/capabilities")
async def health_capabilities() -> Response:
    """Independent per-capability status (database/persona/local_llm/external_llm/
    embedding/worker_pool/tts/graph_memory) without a global ready decision."""
    return JSONResponse(status_code=200, content=await dependencies.capability_report())


@app.post("/channels/qq/onebot/events", response_model=ChannelWebhookResponse, response_model_exclude_none=True)
async def receive_qq_onebot_event(
    event: OneBotEvent,
    _: None = Depends(dependencies.require_qq_onebot_event_authorization),
    session: Session = Depends(get_session),
    router: ProviderRouter = Depends(get_provider_router),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    outbound_sender: QQOutboundSender = Depends(get_qq_outbound_sender),
    review_generator: ReviewCandidateGenerator = Depends(get_review_candidate_generator),
) -> ChannelWebhookResponse:
    if event.post_type == "notice":
        qq_batcher.recall(event)
        buffered_recalled = recall_buffered(session, event)
        cancelled = cancel_onebot_recalled_event(session, event)
        if buffered_recalled or cancelled:
            record_trace(session, event, decision="recalled", reason="message_recalled")
            return ChannelWebhookResponse(action="ignored")
        if remember_early_recall(session, event):
            record_trace(session, event, decision="recalled", reason="recall_before_message")
            return ChannelWebhookResponse(action="ignored")
        if event.notice_type in {"group_recall", "friend_recall"}:
            record_trace(session, event, decision="ignored", reason="recall_not_pending")
        return ChannelWebhookResponse(action="ignored")
    if event.post_type != "message":
        return ChannelWebhookResponse(action="ignored")
    policy = read_qq_runtime_policy(get_qq_runtime_policy(session))
    review_adapted = onebot_to_channel_message(
        event,
        group_enabled=True,
        group_allowlist={str(event.group_id)} if event.group_id is not None else set(),
        require_group_mention=False,
        known_bot_user_ids=set(dependencies.settings.qq_known_bot_user_ids),
    )
    if review_adapted.message is not None and review_adapted.outbound_kind == "private":
        command = review_adapted.message.content.split(maxsplit=1)
        if (
            len(command) == 2
            and command[0].lower() in {"/bind", "bind", "绑定"}
            and 20 <= len(command[1]) <= 64
            and command[1].isascii()
            and all(character.isalnum() or character in "-_" for character in command[1])
        ):
            accept_qq_binding_code(
                session,
                review_adapted.message.channel_user_key,
                command[1],
                raw_event_id=review_adapted.message.raw_event_id,
            )
            record_trace(session, event, decision="ignored", reason="binding_command")
            return ChannelWebhookResponse(action="ignored")
    if review_adapted.message is not None:
        review_mode = resolve_review_mode(
            session,
            review_adapted.outbound_kind or "private",
            review_adapted.outbound_target or review_adapted.message.channel_user_key,
        )
        if review_mode is not None and review_mode.mode != "off" and review_mode.passive_enabled:
            if event.self_id is not None and event.message_id is not None:
                try:
                    review_event, _, _ = ingest_onebot_event(session, str(event.self_id), event)
                    if review_event is not None and review_event.status in {"pending", "generating"}:
                        await generate_review_candidates(
                            session,
                            review_event.id,
                            review_generator,
                            knowledge_service=knowledge_service,
                        )
                except ReviewError as exc:
                    raise HTTPException(status_code=422, detail=exc.code) from exc
            record_trace(session, event, decision="review", reason=f"review_mode:{review_mode.mode}"[:64], adapted=review_adapted)
            return ChannelWebhookResponse(action="ignored")
    adapted = onebot_to_channel_message(
        event,
        group_enabled=policy.effective_group_chat_enabled,
        group_allowlist=set(dependencies.settings.qq_group_allowlist),
        require_group_mention=False,
        known_bot_user_ids=set(dependencies.settings.qq_known_bot_user_ids),
    )
    if adapted.message is None:
        record_trace(session, event, decision=adapted.action, reason=adapted.reason or "not_processable")
        return ChannelWebhookResponse(action=adapted.action)
    if policy.emergency_stop:
        record_trace(session, event, decision="stopped", reason="emergency_stop", adapted=adapted)
        return ChannelWebhookResponse(action="ignored")
    if recalled_before_arrival(session, adapted):
        record_trace(session, event, decision="ignored", reason="recalled_before_arrival", adapted=adapted)
        return ChannelWebhookResponse(action="ignored")
    await _recover_stale_qq_batches_if_due(session, router, knowledge_service, outbound_sender)
    window_ms = policy.batch_window_ms
    trigger = "private"
    if adapted.outbound_kind == "group":
        decision = evaluate_group_rules(
            session,
            adapted,
            require_mention_default=dependencies.settings.qq_group_require_mention,
            follow_up_pending=bool(window_ms) and pending_follow_up(session, adapted, policy.batch_max_wait_ms),
        )
        if not decision.allowed:
            record_trace(session, event, decision="ignored", reason=decision.reason, adapted=adapted)
            return ChannelWebhookResponse(action="ignored")
        trigger = decision.trigger or "group"
    if window_ms and adapted.bot_id and adapted.message_id:
        if not buffer_inbound(session, adapted, trigger):
            reason = "recalled_before_arrival" if recalled_before_arrival(session, adapted) else "duplicate_buffered"
            record_trace(session, event, decision="ignored", reason=reason, adapted=adapted)
            return ChannelWebhookResponse(action="ignored")
        session.rollback()
        batch = await qq_batcher.collect(
            adapted, window=window_ms / 1000,
            max_wait=policy.batch_max_wait_ms / 1000,
            max_items=policy.batch_max_items,
        )
        if not batch:
            record_trace(session, event, decision="batched", reason="merged_into_batch", adapted=adapted)
            return ChannelWebhookResponse(action="ignored")
        batch = claim_buffered(session, batch)
        if not batch:
            record_trace(session, event, decision="ignored", reason="batch_recalled", adapted=adapted)
            return ChannelWebhookResponse(action="ignored")
        policy = read_qq_runtime_policy(get_qq_runtime_policy(session))
        if policy.emergency_stop or (batch[0].outbound_kind == "group" and not policy.effective_group_chat_enabled):
            finish_buffered(session, batch, "DISCARDED")
            record_trace(session, event, decision="stopped", reason="policy_changed_during_batch", adapted=adapted)
            return ChannelWebhookResponse(action="ignored")
    else:
        batch = (adapted,)
    return await _process_qq_batch(
        session, event, batch, trigger, policy, router, knowledge_service, outbound_sender,
    )


_QQ_RECOVERY_INTERVAL_SECONDS = 30.0
_qq_recovery_last_run = 0.0


async def _recover_stale_qq_batches_if_due(
    session: Session, router: ProviderRouter, knowledge_service: KnowledgeService, outbound_sender: QQOutboundSender,
) -> None:
    global _qq_recovery_last_run
    now = time.monotonic()
    if now - _qq_recovery_last_run < _QQ_RECOVERY_INTERVAL_SECONDS:
        return
    _qq_recovery_last_run = now
    try:
        await _recover_stale_qq_batches(session, router, knowledge_service, outbound_sender)
    except Exception:
        session.rollback()
        logger.exception("qq_buffer_recovery_failed")


async def _recover_stale_qq_batches(
    session: Session, router: ProviderRouter, knowledge_service: KnowledgeService, outbound_sender: QQOutboundSender,
) -> QQBufferRecoveryRead:
    policy = read_qq_runtime_policy(get_qq_runtime_policy(session))
    if policy.emergency_stop:
        return QQBufferRecoveryRead(recovered_batches=0, recovered_messages=0, discarded_messages=0)
    batches, discarded = stale_buffered_batches(
        session, max_wait_ms=policy.batch_max_wait_ms, max_items=policy.batch_max_items,
    )
    recovered_batches = recovered_messages = 0
    for entries in batches:
        items = claim_buffered(session, tuple(item for item, _ in entries))
        if not items:
            continue
        leader = items[0]
        synthetic = OneBotEvent(
            post_type="message",
            self_id=leader.bot_id,
            message_type=leader.outbound_kind if leader.outbound_kind in {"private", "group"} else "private",
            user_id=leader.message.channel_user_key if leader.message else None,
            group_id=leader.outbound_target if leader.outbound_kind == "group" else None,
            message_id=leader.message_id,
        )
        try:
            await _process_qq_batch(
                session, synthetic, items, entries[0][1] or "recovered", policy,
                router, knowledge_service, outbound_sender, recovered=True,
            )
        except HTTPException:
            pass
        recovered_batches += 1
        recovered_messages += len(items)
    return QQBufferRecoveryRead(
        recovered_batches=recovered_batches, recovered_messages=recovered_messages, discarded_messages=discarded,
    )


async def _process_qq_batch(
    session: Session,
    event: OneBotEvent,
    batch: tuple[OneBotAdaptation, ...],
    trigger: str,
    policy: QQRuntimePolicyRead,
    router: ProviderRouter,
    knowledge_service: KnowledgeService,
    outbound_sender: QQOutboundSender,
    *,
    recovered: bool = False,
) -> ChannelWebhookResponse:
    adapted = batch[0]
    assert adapted.message is not None
    qq_router = web_models.qq_chat_router(
        router,
        mode=policy.effective_chat_mode,
        allow_external_analysis=policy.effective_external_analysis_enabled,
    )
    reason = f"recovered:{trigger}" if recovered else trigger
    try:
        result = await QQChannelService(session, qq_router, knowledge_service).process(
            adapted.message,
            display_name=adapted.display_name or adapted.message.channel_user_key,
            message_id=adapted.message_id,
            outbound_sender=outbound_sender,
            outbound_enabled=policy.effective_outbound_enabled,
            outbound_kind=adapted.outbound_kind or "private",
            outbound_target=adapted.outbound_target or adapted.message.channel_user_key,
            daily_reply_limit=policy.daily_reply_limit,
            per_minute_reply_limit=policy.per_minute_reply_limit,
            batch_tail=batch[1:],
            trigger_reason=reason[:32],
            personal_memory=dependencies.settings.qq_private_personal_memory_enabled,
            allow_knowledge_embedding=dependencies.personal_gte_available(knowledge_service),
        )
    except QQRateLimitError as exc:
        session.rollback()
        finish_buffered(session, batch, "DISCARDED")
        record_trace(session, event, decision="rate_limited", reason=exc.code, adapted=adapted)
        raise HTTPException(status_code=429, detail="QQ channel rate limit reached") from exc
    except Exception as exc:
        session.rollback()
        finish_buffered(session, batch)
        record_trace(
            session, event, decision="failed", reason=_qq_failure_reason(exc), adapted=adapted,
            channel_event_id=_qq_channel_event_id(session, adapted),
        )
        if isinstance(exc, PermissionError):
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if isinstance(exc, LookupError):
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if isinstance(exc, ProviderUnavailableError):
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        raise
    finish_buffered(session, batch)
    record_trace(
        session, event,
        decision="replied" if result.action == "reply" else result.action,
        reason=reason if result.action == "reply" else "duplicate_or_superseded",
        adapted=adapted,
        channel_event_id=_qq_channel_event_id(session, adapted),
    )
    return ChannelWebhookResponse(
        action=result.action,
        message=result.reply.content if result.reply is not None else None,
        outbound=ChannelOutboundRead(
            enabled=result.outbound.enabled,
            status=result.outbound.status.split(":", maxsplit=1)[0],
        ) if result.outbound is not None else None,
    )


def _qq_failure_reason(exc: Exception) -> str:
    if isinstance(exc, PermissionError):
        return "permission_denied"
    if isinstance(exc, LookupError):
        return "conflict"
    if isinstance(exc, ProviderUnavailableError):
        return "provider_unavailable"
    return f"error:{type(exc).__name__}"[:64]


def _qq_channel_event_id(session: Session, adapted: OneBotAdaptation) -> UUID | None:
    if adapted.message is None:
        return None
    return session.scalar(select(ChannelEvent.id).where(
        ChannelEvent.channel == "qq", ChannelEvent.raw_event_id == adapted.message.raw_event_id,
    ))


@app.post("/auth/dev-login", response_model=AuthTokenRead)
def dev_login(login: DevLoginRequest, request: Request, session: Session = Depends(get_session)) -> AuthTokenRead:
    if dependencies.settings.app_env == "production" or not dependencies.settings.enable_dev_auth:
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


PASSWORD_LOCK_THRESHOLD = 5
PASSWORD_LOCK_DURATION = timedelta(minutes=15)
PASSWORD_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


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
    credential = session.scalar(
        select(UserPasswordCredential).where(UserPasswordCredential.user_id == user.id).with_for_update()
    ) if user else None
    password = login.password.get_secret_value()
    password_matches = verify_password(password, credential.password_hash if credential else PASSWORD_DUMMY_HASH)
    now = datetime.now(UTC)
    if credential is not None and credential.locked_until is not None:
        locked_until = credential.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=UTC)
        if locked_until > now:
            raise _invalid_login()
        credential.locked_until = None
        credential.failed_attempt_count = 0
    valid = (
        user is not None
        and user.is_active
        and credential is not None
        and not credential.disabled
        and credential.password_algorithm == PASSWORD_ALGORITHM
        and password_matches
    )
    if not valid:
        if credential is not None:
            credential.failed_attempt_count += 1
            if credential.failed_attempt_count >= PASSWORD_LOCK_THRESHOLD:
                credential.locked_until = now + PASSWORD_LOCK_DURATION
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


@app.post("/me/password", status_code=204)
def change_own_password(
    body: ChangeOwnPassword, user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> Response:
    lock_writes(session)
    credential = session.scalar(select(UserPasswordCredential).where(
        UserPasswordCredential.user_id == user.id,
    ).with_for_update())
    now = datetime.now(UTC)
    if credential is None or credential.disabled or credential.password_algorithm != PASSWORD_ALGORITHM:
        raise HTTPException(409, "账号未启用密码登录")
    if credential.locked_until is not None:
        if credential.locked_until.replace(tzinfo=UTC) > now:
            raise HTTPException(429, "尝试次数过多，请稍后重试")
        credential.locked_until = None
        credential.failed_attempt_count = 0
    if not verify_password(body.current_password.get_secret_value(), credential.password_hash):
        credential.failed_attempt_count += 1
        if credential.failed_attempt_count >= PASSWORD_LOCK_THRESHOLD:
            credential.locked_until = now + PASSWORD_LOCK_DURATION
        session.commit()
        raise HTTPException(422, "当前密码不正确")
    new_password = body.new_password.get_secret_value()
    _require_password_strength(new_password)
    if new_password == body.current_password.get_secret_value():
        raise HTTPException(422, "新密码必须不同于当前密码")
    credential.password_hash = hash_password(new_password)
    credential.password_updated_at = now
    credential.must_change_password = False
    credential.failed_attempt_count = 0
    _revoke_user_sessions(session, user.id)
    _audit_user_management(session, user, user, "password_changed", {"sessions_revoked": True})
    session.commit()
    return Response(status_code=204)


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


def _require_bound_worker(
    authorization: str | None,
    worker_id: str,
    session: Session,
    *,
    require_bound_identity: bool = False,
) -> None:
    bound_worker_id = dependencies.resolve_bound_worker_id(authorization, session)
    if bound_worker_id is not None and bound_worker_id != worker_id:
        raise HTTPException(status_code=403, detail="Worker credential does not match the requested worker")
    if require_bound_identity and bound_worker_id is None:
        raise HTTPException(status_code=403, detail="Worker credential does not match the requested worker")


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
    # User and assistant messages of the same turn can share a single transaction
    # timestamp, so order deterministically by turn group, role rank (user before
    # assistant), and id.
    messages = session.scalars(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(*message_order_asc())
    ).all()
    trace_ids = {message.trace_id for message in messages if message.role == "assistant" and message.trace_id}
    traces = {
        trace.id: trace.payload
        for trace in session.scalars(select(InteractionTrace).where(InteractionTrace.id.in_(trace_ids)))
    } if trace_ids else {}
    return [
        UserMessageRead.model_validate(
            {**UserMessageRead.model_validate(message).model_dump(),
             "knowledge_sources": traces.get(message.trace_id, {}).get("knowledge_sources", []) if message.role == "assistant" else [],
             "inference": _message_inference(traces.get(message.trace_id, {})) if message.role == "assistant" else None},
        )
        for message in messages
    ]


@app.post("/user/sessions/{session_id}/messages/cancel", response_model=CancelGenerationResult)
def cancel_user_session_generation(
    session_id: str,
    request: CancelGenerationRequest,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> CancelGenerationResult:
    _owned_session(session_id, current_user, session)
    managed = dependencies.settings.web_managed_models_enabled
    if managed:
        try:
            lock_chat_session(session, session_id, current_user.id)
        except ModelRoutingError as exc:
            raise HTTPException(exc.http_status or 503, str(exc)) from exc
        if session.scalar(select(Message.id).where(
            Message.session_id == session_id, Message.trace_id == request.generation_id, Message.role == "assistant",
        )) is not None:
            return CancelGenerationResult(session_id=session_id, generation_id=request.generation_id, cancelled=False)
    cancelled = InferenceJobService(session).cancel_by_generation(session_id, request.generation_id, mark_pending=managed)
    return CancelGenerationResult(
        session_id=session_id,
        generation_id=request.generation_id,
        cancelled=cancelled,
    )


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


def _effective_worker_statuses(session: Session) -> dict[str, int]:
    counts: dict[str, int] = {}
    for worker in WorkerRegistryService(session).list():
        status_key = worker.effective_status.value
        counts[status_key] = counts.get(status_key, 0) + 1
    return counts


@app.get("/admin/overview", response_model=AdminOverviewRead)
async def get_admin_overview(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> AdminOverviewRead:
    del current_user
    worker_statuses = _effective_worker_statuses(session)
    queue = {
        status: int(count)
        for status, count in session.execute(select(InferenceJob.status, func.count()).group_by(InferenceJob.status)).all()
    }
    training_queue = {
        status: int(count)
        for status, count in session.execute(select(TrainingJob.status, func.count()).group_by(TrainingJob.status)).all()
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
        training_queue=training_queue,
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
    worker_statuses = _effective_worker_statuses(session)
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
    session: Session = Depends(get_session),
) -> DialogueLabQQChannelRead:
    del current_user
    broker_status = qq_login.status()
    policy = read_qq_runtime_policy(get_qq_runtime_policy(session))
    return DialogueLabQQChannelRead(
        inbound_enabled=dependencies.settings.qq_channel_token is not None,
        outbound_enabled=policy.effective_outbound_enabled,
        supported_message_types=["private_text", "group_text"],
        deduplication_enabled=True,
        runtime_control_available=broker_status.broker_state == "healthy",
    )


@app.get("/admin/dialogue-lab/qq-channel/policy", response_model=QQRuntimePolicyRead)
def get_dialogue_lab_qq_policy(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> QQRuntimePolicyRead:
    return read_qq_runtime_policy(get_qq_runtime_policy(session))


@app.patch("/admin/dialogue-lab/qq-channel/policy", response_model=QQRuntimePolicyRead)
def patch_dialogue_lab_qq_policy(
    request: QQRuntimePolicyPatch,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> QQRuntimePolicyRead:
    try:
        policy = update_qq_runtime_policy(session, current_user, request)
    except QQPolicyError as exc:
        detail = "QQ policy confirmation rejected" if str(exc) == "confirmation_rejected" else str(exc)
        raise HTTPException(status_code=422, detail=detail) from exc
    return read_qq_runtime_policy(policy)


@app.get("/admin/dialogue-lab/qq-channel/groups", response_model=list[QQGroupPolicyRead])
def list_dialogue_lab_qq_groups(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[QQGroupPolicyRead]:
    return list_qq_group_policies(session)


@app.put("/admin/dialogue-lab/qq-channel/groups/{group_id}", response_model=QQGroupPolicyRead)
def put_dialogue_lab_qq_group(
    group_id: str,
    request: QQGroupPolicyWrite,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> QQGroupPolicyRead:
    try:
        row = put_qq_group_policy(session, current_user, group_id, request)
    except QQPolicyError as exc:
        detail = "QQ policy confirmation rejected" if str(exc) == "confirmation_rejected" else str(exc)
        raise HTTPException(status_code=422, detail=detail) from exc
    return read_qq_group_policy(group_id, row)


@app.get("/admin/dialogue-lab/qq-channel/traces", response_model=list[QQEventTraceRead])
def list_dialogue_lab_qq_traces(
    limit: int = Query(default=100, ge=1, le=500),
    decision: str | None = Query(default=None, max_length=24),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[QQEventTraceRead]:
    statement = select(QQEventTrace).order_by(QQEventTrace.created_at.desc()).limit(limit)
    if decision:
        statement = statement.where(QQEventTrace.decision == decision)
    return [
        QQEventTraceRead(
            trace_id=row.id,
            created_at=row.created_at,
            post_type=row.post_type,
            message_type=row.message_type,
            notice_type=row.notice_type,
            group_id_masked=_mask_qq_id(row.group_id),
            user_id_masked=_mask_qq_id(row.channel_user_key),
            message_id=row.message_id,
            decision=row.decision,
            reason=row.reason,
            content_preview=row.content_preview,
            channel_event_id=row.channel_event_id,
        )
        for row in session.scalars(statement)
    ]


@app.get("/admin/dialogue-lab/qq-channel/transport", response_model=QQTransportStatusRead)
async def get_dialogue_lab_qq_transport(
    _: User = Depends(dependencies.require_current_admin_user),
    qq_login: QQLoginService = Depends(dependencies.get_qq_login_service),
    session: Session = Depends(get_session),
) -> QQTransportStatusRead:
    policy = read_qq_runtime_policy(get_qq_runtime_policy(session))
    settings = dependencies.settings
    sink: Literal["disabled", "contract_capture", "onebot_unverified", "unreachable"] = "disabled"
    if policy.effective_outbound_enabled and settings.qq_napcat_api_base_url:
        sink = await _probe_qq_outbound_sink(settings.qq_napcat_api_base_url)
    broker_state = qq_login.status().broker_state if settings.qq_broker_enabled else None
    napcat_state: Literal["not_deployed", "broker_unhealthy", "broker_healthy"] = (
        "not_deployed" if broker_state is None
        else "broker_healthy" if broker_state == "healthy"
        else "broker_unhealthy"
    )
    buffered, recoverable = buffer_counts(session, max_wait_ms=policy.batch_max_wait_ms)
    return QQTransportStatusRead(
        inbound_enabled=settings.qq_channel_token is not None,
        outbound_sink=sink,
        napcat_state=napcat_state,
        inference_enabled=not policy.emergency_stop,
        emergency_stop=policy.emergency_stop,
        buffered_messages=buffered,
        recoverable_messages=recoverable,
    )


async def _probe_qq_outbound_sink(base_url: str) -> Literal["contract_capture", "onebot_unverified", "unreachable"]:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{base_url.rstrip('/')}/health")
    except httpx.HTTPError:
        return "unreachable"
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.status_code == 200 and isinstance(body, dict) and body.get("kind") == "synthetic-contract":
        return "contract_capture"
    return "onebot_unverified"


@app.post("/admin/dialogue-lab/qq-channel/recover-buffered", response_model=QQBufferRecoveryRead)
async def recover_dialogue_lab_qq_buffer(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
    router: ProviderRouter = Depends(get_provider_router),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    outbound_sender: QQOutboundSender = Depends(get_qq_outbound_sender),
) -> QQBufferRecoveryRead:
    return await _recover_stale_qq_batches(session, router, knowledge_service, outbound_sender)


@app.get("/admin/dialogue-lab/qq-channel/events", response_model=list[QQChannelEventRead])
def list_dialogue_lab_qq_events(
    limit: int = Query(default=100, ge=1, le=500),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[QQChannelEventRead]:
    rows = session.scalars(
        select(ChannelEvent)
        .where(ChannelEvent.channel == "qq")
        .order_by(ChannelEvent.created_at.desc())
        .limit(limit)
    )
    return [
        QQChannelEventRead(
            event_id=row.id,
            bot_id=row.bot_id,
            message_type=row.message_type,
            group_id_masked=_mask_qq_id(row.group_id),
            user_id_masked=_mask_qq_id(row.channel_user_key) or "***",
            status=row.status,
            outbound_status=row.outbound_status,
            failure_category=row.failure_category,
            trigger_reason=row.trigger_reason,
            model_provider=row.model_provider,
            reply_preview=row.reply_content[:200] if row.reply_content else None,
            created_at=row.created_at,
        )
        for row in rows
    ]


@app.post("/admin/dialogue-lab/qq-channel/simulate", response_model=QQSimulationRead)
def simulate_dialogue_lab_qq_event(
    request: QQSimulationRequest,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> QQSimulationRead:
    policy = read_qq_runtime_policy(get_qq_runtime_policy(session))
    adapted = onebot_to_channel_message(
        request.event,
        group_enabled=policy.effective_group_chat_enabled,
        group_allowlist=set(dependencies.settings.qq_group_allowlist),
        require_group_mention=dependencies.settings.qq_group_require_mention,
        known_bot_user_ids=set(dependencies.settings.qq_known_bot_user_ids),
    )
    allowed = adapted.message is not None and dependencies.settings.qq_channel_token is not None
    scope = (
        "qq-group" if adapted.outbound_kind == "group"
        else "qq-private-session" if adapted.outbound_kind == "private"
        else "none"
    )
    reason = (
        "valid_event_no_model_or_outbound"
        if allowed
        else "channel_auth_not_configured" if adapted.message is not None
        else f"adapter_{adapted.action}"
    )
    return QQSimulationRead(
        action=adapted.action,
        allow_reply=allowed,
        memory_scope=scope,
        outbound_target_masked=_mask_qq_id(adapted.outbound_target),
        reason=reason,
    )


@app.post(
    "/admin/dialogue-lab/qq-channel/bindings/challenges",
    response_model=QQBindingChallengeCreated,
)
def create_dialogue_lab_qq_binding_challenge(
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> QQBindingChallengeCreated:
    try:
        challenge, code = create_qq_binding_challenge(session, current_user)
    except QQBindingError as exc:
        raise HTTPException(status_code=429, detail="QQ binding challenge rate limit reached") from exc
    return QQBindingChallengeCreated(
        challenge_id=challenge.id,
        one_time_code=code,
        expires_at=challenge.expires_at,
    )


@app.get("/admin/dialogue-lab/qq-channel/bindings/current", response_model=QQBindingRead)
def get_dialogue_lab_qq_binding(
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> QQBindingRead:
    binding = current_qq_binding(session, current_user)
    return QQBindingRead(
        is_bound=binding is not None,
        qq_subject_masked=mask_qq_subject(binding.provider_subject) if binding else None,
        bound_at=binding.bound_at if binding else None,
    )


@app.get(
    "/admin/dialogue-lab/qq-channel/bindings/challenges/{challenge_id}",
    response_model=QQBindingChallengeStatus,
)
def get_dialogue_lab_qq_binding_challenge(
    challenge_id: UUID,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> QQBindingChallengeStatus:
    try:
        challenge, state = binding_challenge_status(session, current_user, challenge_id)
    except QQBindingError as exc:
        raise HTTPException(status_code=404, detail="QQ binding challenge not found") from exc
    return QQBindingChallengeStatus(
        challenge_id=challenge.id,
        state=state,
        qq_subject_masked=mask_qq_subject(challenge.qq_subject),
        expires_at=challenge.expires_at,
    )


@app.post(
    "/admin/dialogue-lab/qq-channel/bindings/challenges/{challenge_id}/confirm",
    response_model=QQBindingRead,
)
def confirm_dialogue_lab_qq_binding(
    challenge_id: UUID,
    request: QQBindingConfirmRequest,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> QQBindingRead:
    if request.confirm_phrase != "CONFIRM QQ IDENTITY BINDING":
        session.add(AdminOperationAuditEvent(
            actor_user_id=current_user.id,
            action="qq_binding.confirm",
            target="qq_identity",
            result="rejected",
            request_id=request.request_id,
            confirmation_matched=False,
            redacted_summary="QQ identity binding confirmation rejected",
        ))
        session.commit()
        raise HTTPException(status_code=422, detail="QQ binding confirmation rejected")
    try:
        binding = confirm_qq_binding(session, current_user, challenge_id, request.request_id)
    except QQBindingError as exc:
        status = 409 if exc.code != "challenge_not_ready" else 422
        raise HTTPException(status_code=status, detail=exc.code) from exc
    return QQBindingRead(
        is_bound=True,
        qq_subject_masked=mask_qq_subject(binding.provider_subject),
        bound_at=binding.bound_at,
    )


@app.delete("/admin/dialogue-lab/qq-channel/bindings/current", response_model=QQBindingRead)
def revoke_dialogue_lab_qq_binding(
    request: QQBindingConfirmRequest,
    current_user: User = Depends(dependencies.require_current_user),
    session: Session = Depends(get_session),
) -> QQBindingRead:
    if request.confirm_phrase != "UNBIND QQ IDENTITY":
        session.add(AdminOperationAuditEvent(
            actor_user_id=current_user.id,
            action="qq_binding.revoke",
            target="qq_identity",
            result="rejected",
            request_id=request.request_id,
            confirmation_matched=False,
            redacted_summary="QQ identity unbind confirmation rejected",
        ))
        session.commit()
        raise HTTPException(status_code=422, detail="QQ unbind confirmation rejected")
    revoked = revoke_qq_binding(session, current_user, request.request_id)
    if not revoked:
        return QQBindingRead(is_bound=False)
    return QQBindingRead(is_bound=False)


def _mask_qq_id(value: str | None) -> str | None:
    if value is None:
        return None
    return f"***{value[-4:]}" if len(value) > 4 else "***"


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
    job = session.get(TrainingJob, job_id)
    if job is None:
        raise _local_model_error(LocalModelNotFoundError(str(job_id)))
    mode = job.training_mode or "mock"
    if mode in {"real", "canary"}:
        # Route REAL/CANARY jobs through the orchestration service so the state
        # machine (not the mock setter) drives the transition.
        try:
            result = TrainingOrchestrationService(session).cancel_training_job(job_id, current_user)
        except (TrainingNotFoundError, TrainingValidationError) as error:
            raise _training_error(error) from error
    else:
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
    try:
        result = LocalModelService(session).create_model_version(request, current_user)
    except (LocalModelNotFoundError, LocalModelValidationError) as error:
        raise _local_model_error(error) from error
    session.commit()
    return result


@app.post("/admin/local-model/model-versions/{model_id}/mark-candidate", response_model=ModelVersionRead)
def mark_local_model_candidate(model_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> ModelVersionRead:
    try:
        result = LocalModelService(session).mark_candidate(model_id, current_user)
    except (LocalModelNotFoundError, LocalModelValidationError) as error:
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
    current_user: User = Depends(dependencies.require_worker_observer),
    session: Session = Depends(get_session),
) -> list[AdminWorkerRead]:
    result = [
        AdminWorkerRead(
            worker_id=worker.worker_id,
            status=worker.status.value,
            effective_status=worker.effective_status.value,
            enabled=worker.enabled,
            capabilities=[capability.value for capability in worker.capabilities],
            capability_statuses={key: value.value for key, value in worker.capability_statuses.items()},
            gpu_name=worker.gpu_name,
            gpu_count=worker.gpu_count,
            vram_total_mb=worker.vram_total_mb,
            vram_used_mb=worker.vram_used_mb,
            vram_free_mb=worker.vram_free_mb,
            gpu_utilization_percent=worker.gpu_utilization_percent,
            gpu_temperature_c=worker.gpu_temperature_c,
            loaded_model=worker.loaded_model,
            current_task_id=worker.current_task_id,
            service_version=worker.service_version,
            last_error_category=worker.last_error_category,
            last_heartbeat_at=worker.last_heartbeat_at,
            last_seen_at=worker.last_seen_at,
        )
        for worker in WorkerRegistryService(session).list()
    ]
    if not current_user.is_admin:
        session.add(AdminOperationAuditEvent(
            actor_user_id=current_user.id, action="ops.worker_snapshot.read", target="workers",
            result="success", confirmation_matched=False,
            redacted_summary="Worker snapshots viewed", metadata_={},
        ))
        session.commit()
    return result


@app.get("/admin/workers/{worker_id}/telemetry-history", response_model=AdminWorkerTelemetryHistoryRead)
def get_admin_worker_telemetry_history(
    worker_id: str,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(dependencies.require_worker_observer),
    session: Session = Depends(get_session),
) -> AdminWorkerTelemetryHistoryRead:
    if session.scalar(select(WorkerNode.id).where(WorkerNode.worker_id == worker_id)) is None:
        raise HTTPException(status_code=404, detail="Worker not found")
    enabled = dependencies.settings.worker_telemetry_history_enabled
    samples = []
    if enabled:
        records = session.scalars(
            select(WorkerTelemetrySample)
            .where(
                WorkerTelemetrySample.worker_id == worker_id,
                WorkerTelemetrySample.observed_at >= datetime.now(UTC) - TELEMETRY_RETENTION,
            )
            .order_by(WorkerTelemetrySample.observed_at.desc(), WorkerTelemetrySample.id.desc())
            .limit(limit)
        )
        samples = [AdminWorkerTelemetrySampleRead.model_validate(record) for record in records]
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="ops.worker_telemetry.read", target=worker_id[:96], result="success",
        confirmation_matched=False, redacted_summary="Worker telemetry history viewed", metadata_={},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return AdminWorkerTelemetryHistoryRead(
        collection_enabled=enabled, retention_days=TELEMETRY_RETENTION.days, samples=samples,
    )


@app.get("/admin/operations/journal", response_model=AdminJournalIndexRead)
def admin_journal_index(
    response: Response,
    unit: str | None = Query(default=None, max_length=136),
    priority: int | None = Query(default=None, ge=0, le=7),
    trace_id: UUID | None = None,
    job_id: UUID | None = None,
    worker_id: str | None = Query(default=None, min_length=1, max_length=64),
    since: datetime | None = None,
    until: datetime | None = None,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> AdminJournalIndexRead:
    if unit is not None and not JOURNAL_UNIT.fullmatch(unit):
        raise HTTPException(status_code=422, detail="Invalid service unit")
    if any(value is not None and value.utcoffset() is None for value in (since, until)):
        raise HTTPException(status_code=422, detail="Timestamps must include a timezone")
    if since is not None and until is not None and since > until:
        raise HTTPException(status_code=422, detail="Invalid time range")
    path = dependencies.settings.journal_index_path
    result = AdminJournalIndexRead(configured=path is not None, sources=[], events=[], next_after=None, has_more=False)
    if path is not None:
        clauses = ["id > ?"]
        values: list[object] = [after]
        for column, value in (("unit", unit), ("priority", priority), ("trace_id", str(trace_id) if trace_id else None),
                              ("job_id", str(job_id) if job_id else None),
                              ("worker_id", sha256(worker_id.encode()).hexdigest() if worker_id else None)):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        for op, value in ((">=", since), ("<=", until)):
            if value is not None:
                clauses.append(f"timestamp_us {op} ?")
                values.append(int(value.timestamp() * 1_000_000))
        try:
            with closing(open_reader(path)) as db:
                sources = db.execute("SELECT unit,state,last_success FROM sources ORDER BY unit").fetchall()
                rows = db.execute(
                    "SELECT id,unit,timestamp_us,priority,trace_id,job_id,worker_id FROM events WHERE "
                    + " AND ".join(clauses) + " ORDER BY id ASC LIMIT ?", (*values, limit + 1),
                ).fetchall()
        except (OSError, ValueError, sqlite3.Error):
            session.add(AdminOperationAuditEvent(
                actor_user_id=current_user.id, action="ops.journal.read", target="journal-index",
                result="unavailable", confirmation_matched=False,
                redacted_summary="Journal index unavailable", metadata_={},
            ))
            session.commit()
            raise HTTPException(status_code=503, detail="Journal index unavailable") from None
        now = datetime.now(UTC)
        for source in sources:
            last = datetime.fromisoformat(source["last_success"]) if source["last_success"] else None
            state = "error" if source["state"] == "error" else "unknown" if last is None or last > now + timedelta(minutes=1) else (
                "stale" if now - last > timedelta(minutes=2) else "ok"
            )
            result.sources.append(AdminJournalSourceRead(unit=source["unit"], state=state, last_success=last))
        result.has_more = len(rows) > limit
        for row in rows[:limit]:
            result.events.append(AdminJournalEventRead(
                id=row["id"], unit=row["unit"], timestamp=datetime.fromtimestamp(row["timestamp_us"] / 1_000_000, UTC),
                priority=row["priority"], trace_id=row["trace_id"], job_id=row["job_id"], worker_fingerprint=row["worker_id"],
            ))
        result.next_after = result.events[-1].id if result.events else None
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="ops.journal.read", target="journal-index", result="success",
        confirmation_matched=False, redacted_summary="Journal metadata index viewed", metadata_={},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/admin/operations/jobs/{kind}/{job_id}", response_model=AdminJobObservationRead)
def admin_job_observation(
    kind: Literal["inference", "training"],
    job_id: UUID,
    response: Response,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> AdminJobObservationRead:
    def safe_error(value: str | None, allowed: set[str]) -> str | None:
        return value if value in allowed else ("unknown" if value else None)

    if kind == "inference":
        job = session.get(InferenceJob, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        result = AdminJobObservationRead(
            job_id=job.id, kind=kind, status=job.status, worker_id=job.claimed_by_worker_id or job.target_worker_id,
            started_at=job.claimed_at, completed_at=job.completed_at, failed_at=job.failed_at,
            error_category=safe_error(job.error_code, {item.value for item in InferenceErrorCode}), trace_id=job.trace_id,
            trace_recorded=session.get(InteractionTrace, job.trace_id) is not None, log_coverage="unavailable",
            updated_at=job.updated_at,
        )
    else:
        training = session.get(TrainingJob, job_id)
        if training is None:
            raise HTTPException(status_code=404, detail="Job not found")
        result = AdminJobObservationRead(
            job_id=training.id, kind=kind, status=training.status,
            worker_id=training.claimed_by_worker_id or training.target_worker_id, started_at=training.started_at,
            completed_at=training.completed_at, failed_at=training.failed_at,
            error_category=safe_error(training.error_category, {"queue_ttl_expired", "claim_lease_expired", "execution_timeout"}),
            trace_id=None, trace_recorded=None, log_coverage="unavailable", updated_at=training.updated_at,
        )
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="ops.job.read", target=str(job_id), result="success",
        confirmation_matched=False, redacted_summary="Job observation viewed", metadata_={"kind": kind},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/admin/workers/{worker_id}/jobs", response_model=list[AdminWorkerJobRead])
def admin_worker_jobs(
    worker_id: str,
    response: Response,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=500),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminWorkerJobRead]:
    if session.scalar(select(WorkerNode.id).where(WorkerNode.worker_id == worker_id)) is None:
        raise HTTPException(status_code=404, detail="Worker not found")
    inference = session.scalars(select(InferenceJob).where(or_(
        InferenceJob.target_worker_id == worker_id, InferenceJob.claimed_by_worker_id == worker_id,
    )).order_by(InferenceJob.updated_at.desc(), InferenceJob.id.desc()).limit(offset + limit))
    training = session.scalars(select(TrainingJob).where(or_(
        TrainingJob.target_worker_id == worker_id, TrainingJob.claimed_by_worker_id == worker_id,
    )).order_by(TrainingJob.updated_at.desc(), TrainingJob.id.desc()).limit(offset + limit))
    jobs = [
        AdminWorkerJobRead(job_id=job.id, kind=kind, status=job.status,
                           association="claimed" if job.claimed_by_worker_id == worker_id else "targeted",
                           updated_at=job.updated_at,
                           trace_id=job.trace_id if isinstance(job, InferenceJob) else None)
        for kind, records in (("inference", inference), ("training", training))
        for job in records
    ]
    jobs.sort(key=lambda job: (
        job.updated_at if job.updated_at.tzinfo else job.updated_at.replace(tzinfo=UTC), str(job.job_id),
    ), reverse=True)
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="ops.worker_jobs.read", target=worker_id[:96], result="success",
        confirmation_matched=False, redacted_summary="Worker job observations viewed", metadata_={},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return jobs[offset:offset + limit]


@app.post(
    "/admin/workers/{worker_id}/control-tasks",
    response_model=WorkerControlTaskRead,
    summary="Queue an audited Worker capability operation",
    description=(
        "Queues only start, stop, or restart for a declared and reported Worker capability. "
        "Requires an administrator, Idempotency-Key, and exact confirmation phrase; never accepts shell commands."
    ),
)
def request_worker_control(
    worker_id: str,
    request: WorkerControlTaskCreate,
    idempotency_key: str = Header(
        alias="Idempotency-Key",
        min_length=16,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    ),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> WorkerControlTaskRead:
    try:
        worker = WorkerRegistryService(session).get(worker_id)
        task, _ = WorkerControlTaskService(session).create(
            worker,
            request,
            idempotency_key,
            current_user,
        )
    except WorkerNotFoundError:
        raise HTTPException(status_code=404, detail="Worker not found") from None
    except WorkerControlConfirmationError as error:
        raise HTTPException(status_code=422, detail="Confirmation phrase rejected") from error
    except WorkerControlConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    session.commit()
    return task_read(task)


@app.get(
    "/admin/workers/{worker_id}/control-tasks",
    response_model=list[WorkerControlTaskRead],
    summary="List a Worker's recent control tasks",
)
def list_worker_control_tasks(
    worker_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(dependencies.require_worker_observer),
    session: Session = Depends(get_session),
) -> list[WorkerControlTaskRead]:
    try:
        WorkerRegistryService(session).get(worker_id)
    except WorkerNotFoundError:
        raise HTTPException(status_code=404, detail="Worker not found") from None
    if current_user.is_admin:
        tasks = WorkerControlTaskService(session).list_for_worker(worker_id, limit)
    else:
        tasks = session.scalars(
            select(WorkerControlTask)
            .where(WorkerControlTask.worker_id == worker_id)
            .order_by(WorkerControlTask.created_at.desc())
            .limit(limit)
        ).all()
        session.add(AdminOperationAuditEvent(
            actor_user_id=current_user.id, action="ops.worker_control_history.read",
            target=worker_id[:96], result="success", confirmation_matched=False,
            redacted_summary="Worker control history viewed", metadata_={},
        ))
    session.commit()
    return [task_read(task) for task in tasks]


@app.get("/admin/provider", response_model=AdminProviderRead)
async def get_admin_provider(current_user: User = Depends(dependencies.require_current_admin_user)) -> AdminProviderRead:
    del current_user
    return await _admin_provider_projection()


@app.post("/admin/provider/diagnostic", response_model=AdminProviderDiagnosticRead)
async def diagnose_admin_provider(
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> AdminProviderDiagnosticRead:
    session.execute(select(OperationsAlert.id).limit(1))
    session.execute(select(OperationsAlertEvent.id).limit(1))
    event_id = AlertService(session).begin_provider_diagnostic(current_user)
    session.commit()
    result = await probe_cloud_provider(
        dependencies.settings.llm_base_url,
        dependencies.settings.llm_api_key,
        connect_timeout=dependencies.settings.llm_connect_timeout,
        read_timeout=dependencies.settings.llm_read_timeout,
    )
    AlertService(session).complete_provider_diagnostic(event_id, result, current_user)
    session.commit()
    return result


def _read_operations_alerts(session: Session, records: list[OperationsAlert]) -> list[OperationsAlertRead]:
    worker_ids = {
        UUID(record.alert_key.removeprefix("worker_offline:"))
        for record in records if record.category == "worker_offline"
    }
    names = dict(session.execute(select(WorkerNode.id, WorkerNode.worker_id).where(WorkerNode.id.in_(worker_ids))).all()) if worker_ids else {}
    return [
        OperationsAlertRead.model_validate(record).model_copy(update={
            "worker_id": names.get(UUID(record.alert_key.removeprefix("worker_offline:")))
            if record.category == "worker_offline" else None,
        })
        for record in records
    ]


@app.get("/admin/operations/alerts", response_model=list[OperationsAlertRead])
def list_operations_alerts(
    response: Response,
    state: Literal["active", "resolved"] | None = None,
    acknowledged: Literal["yes", "no"] | None = None,
    kind: Literal["worker", "provider"] | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=500),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[OperationsAlertRead]:
    statement = select(OperationsAlert)
    if state is not None:
        statement = statement.where(OperationsAlert.state == state)
    if acknowledged == "yes":
        statement = statement.where(OperationsAlert.acknowledged_at.is_not(None))
    elif acknowledged == "no":
        statement = statement.where(OperationsAlert.acknowledged_at.is_(None))
    if kind == "worker":
        statement = statement.where(OperationsAlert.category == "worker_offline")
    elif kind == "provider":
        statement = statement.where(OperationsAlert.alert_key == "cloud_provider_probe")
    records = session.scalars(statement.order_by(OperationsAlert.last_seen_at.desc(), OperationsAlert.id.desc()).offset(offset).limit(limit)).all()
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-WMTEWI-Alerts-Version"] = "1"
    return _read_operations_alerts(session, list(records))


@app.get("/admin/operations/alerts/{alert_id}/events", response_model=list[OperationsAlertEventRead])
def list_operations_alert_events(
    alert_id: UUID,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=500),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[OperationsAlertEventRead]:
    if session.get(OperationsAlert, alert_id) is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    statement = select(OperationsAlertEvent).where(OperationsAlertEvent.alert_id == alert_id).order_by(
        OperationsAlertEvent.created_at.desc(), OperationsAlertEvent.id.desc()
    ).offset(offset).limit(limit)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-WMTEWI-Alerts-Version"] = "1"
    return [OperationsAlertEventRead.model_validate(record) for record in session.scalars(statement)]


@app.post("/admin/operations/alerts/{alert_id}/acknowledge", response_model=OperationsAlertRead)
def acknowledge_operations_alert(
    alert_id: UUID,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> OperationsAlertRead:
    try:
        alert = AlertService(session).acknowledge(alert_id, current_user)
    except AlertNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Alert not found") from exc
    session.commit()
    return _read_operations_alerts(session, [alert])[0]


OPERATION_AUDIT_PREFIXES = {
    "worker": "worker.control.",
    "qq": "qq_login.",
    "training": "training.",
    "model": "local_model.",
    "provider": "provider.",
    "persona": "persona.",
    "ops": "ops.",
}


@app.get("/admin/operations/events", response_model=list[AdminOperationEventRead])
def admin_operation_events(
    category: Literal["worker", "qq", "training", "model", "provider", "persona", "ops"] | None = None,
    result: Literal["accepted", "rejected", "success", "failed", "unavailable", "degraded"] | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminOperationEventRead]:
    if any(value is not None and value.utcoffset() is None for value in (since, until)):
        raise HTTPException(status_code=422, detail="Timestamps must include a timezone")
    if since is not None and until is not None and since > until:
        raise HTTPException(status_code=422, detail="Invalid time range")
    statement = select(AdminOperationAuditEvent)
    if category is not None:
        statement = statement.where(AdminOperationAuditEvent.action.startswith(OPERATION_AUDIT_PREFIXES[category]))
    if result is not None:
        statement = statement.where(AdminOperationAuditEvent.result == result)
    if since is not None:
        statement = statement.where(AdminOperationAuditEvent.created_at >= since.astimezone(UTC))
    if until is not None:
        statement = statement.where(AdminOperationAuditEvent.created_at <= until.astimezone(UTC))
    records = session.scalars(statement.order_by(AdminOperationAuditEvent.created_at.desc(), AdminOperationAuditEvent.id.desc()).limit(limit)).all()
    events = []
    for record in records:
        event_category = next((name for name, prefix in OPERATION_AUDIT_PREFIXES.items() if record.action.startswith(prefix)), "other")
        event_result = record.result if record.result in {"accepted", "rejected", "success", "failed", "unavailable", "degraded"} else "unknown"
        provider_error = record.error_code if record.action == "provider.diagnostic" and record.error_code in get_args(ProviderDiagnosticCategory) else None
        events.append(AdminOperationEventRead.model_validate({
            "id": record.id,
            "category": event_category,
            "result": event_result,
            "request_fingerprint": sha256(record.request_id.encode("utf-8")).hexdigest() if record.request_id else None,
            "provider_error": provider_error,
            "created_at": record.created_at,
        }))
    return events


@app.get("/admin/operations/timeline", response_model=list[AdminTimelineEventRead])
def admin_operations_timeline(
    response: Response,
    source: Literal["audit", "alert", "trace"] | None = None,
    severity: Literal["info", "warning", "error", "unknown"] | None = None,
    trace_id: UUID | None = None,
    job_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    event_type: Literal[
        "accepted", "success", "rejected", "degraded", "failed", "unavailable",
        "triggered", "changed", "resolved", "acknowledged", "recorded", "unknown",
    ] | None = None,
    keyword: str | None = Query(default=None, max_length=80),
    worker_id: str | None = Query(default=None, min_length=1, max_length=128),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=500),
    current_user: User = Depends(dependencies.require_worker_observer),
    session: Session = Depends(get_session),
) -> list[AdminTimelineEventRead]:
    if not current_user.is_admin and (source != "alert" or worker_id is None or trace_id is not None or job_id is not None):
        raise HTTPException(status_code=403, detail="Worker-filtered alert history required")
    if any(value is not None and value.utcoffset() is None for value in (since, until)):
        raise HTTPException(status_code=422, detail="Timestamps must include a timezone")
    if since is not None and until is not None and since > until:
        raise HTTPException(status_code=422, detail="Invalid time range")
    if trace_id is not None and source not in {None, "trace"}:
        raise HTTPException(status_code=422, detail="Trace ID requires trace source")
    if job_id is not None and source not in {None, "trace"}:
        raise HTTPException(status_code=422, detail="Job ID requires trace source")
    if worker_id is not None and (source not in {None, "alert"} or trace_id is not None or job_id is not None):
        raise HTTPException(status_code=422, detail="Worker ID requires alert source and no trace or job ID")
    lower = since.astimezone(UTC) if since else None
    upper = until.astimezone(UTC) if until else None
    events: list[AdminTimelineEventRead] = []
    audit_levels = {
        "info": ("accepted", "success"), "warning": ("rejected", "degraded"),
        "error": ("failed", "unavailable"),
    }
    alert_levels = {"info": ("resolved", "acknowledged"), "warning": ("triggered", "changed")}
    search = keyword.strip().lower() if keyword else ""
    audit_category = case(
        *[(func.substr(AdminOperationAuditEvent.action, 1, len(prefix)) == prefix, name) for name, prefix in OPERATION_AUDIT_PREFIXES.items()],
        else_="other",
    )
    audit_event = case(
        (AdminOperationAuditEvent.result.in_(sum(audit_levels.values(), ())), AdminOperationAuditEvent.result),
        else_="unknown",
    )
    audit_level = case(
        *[(AdminOperationAuditEvent.result.in_(values), name) for name, values in audit_levels.items()],
        else_="unknown",
    )
    alert_category = case(
        (OperationsAlertEvent.category.in_((*get_args(ProviderDiagnosticCategory), "worker_offline")), OperationsAlertEvent.category),
        else_="unknown",
    )
    alert_event = case(
        (OperationsAlertEvent.event_type.in_(sum(alert_levels.values(), ())), OperationsAlertEvent.event_type),
        else_="unknown",
    )
    alert_level = case(
        *[(OperationsAlertEvent.event_type.in_(values), name) for name, values in alert_levels.items()],
        else_="unknown",
    )
    if source in {None, "audit"} and trace_id is None and job_id is None and worker_id is None:
        statement = select(
            AdminOperationAuditEvent.id, audit_category.label("category"),
            audit_event.label("event"), audit_level.label("level"), AdminOperationAuditEvent.created_at,
        )
        if lower:
            statement = statement.where(AdminOperationAuditEvent.created_at >= lower)
        if upper:
            statement = statement.where(AdminOperationAuditEvent.created_at <= upper)
        if severity == "unknown":
            statement = statement.where(not_(AdminOperationAuditEvent.result.in_(sum(audit_levels.values(), ()))))
        elif severity:
            statement = statement.where(AdminOperationAuditEvent.result.in_(audit_levels[severity]))
        if event_type:
            statement = statement.where(audit_event == event_type)
        if search:
            statement = statement.where(or_(
                search in "audit",
                func.lower(audit_category).contains(search, autoescape=True),
                func.lower(audit_event).contains(search, autoescape=True),
                func.lower(audit_level).contains(search, autoescape=True),
            ))
        for row in session.execute(statement.order_by(AdminOperationAuditEvent.created_at.desc(), AdminOperationAuditEvent.id.desc()).limit(offset + limit)):
            events.append(AdminTimelineEventRead(id=row.id, source="audit", category=row.category, event=row.event, severity=row.level, created_at=row.created_at))
    if source in {None, "alert"} and trace_id is None and job_id is None and severity != "error":
        statement = select(
            OperationsAlertEvent.id, alert_event.label("event"), alert_level.label("level"),
            alert_category.label("category"), OperationsAlertEvent.created_at,
        )
        if worker_id is not None:
            worker_key = session.scalar(select(WorkerNode.id).where(WorkerNode.worker_id == worker_id))
            if worker_key is None:
                statement = statement.where(OperationsAlertEvent.id.is_(None))
            else:
                statement = statement.join(OperationsAlert, OperationsAlertEvent.alert_id == OperationsAlert.id).where(
                    OperationsAlert.alert_key == f"worker_offline:{worker_key}",
                    OperationsAlert.category == "worker_offline",
                )
        if lower:
            statement = statement.where(OperationsAlertEvent.created_at >= lower)
        if upper:
            statement = statement.where(OperationsAlertEvent.created_at <= upper)
        if severity == "unknown":
            statement = statement.where(not_(OperationsAlertEvent.event_type.in_(sum(alert_levels.values(), ()))))
        elif severity:
            statement = statement.where(OperationsAlertEvent.event_type.in_(alert_levels[severity]))
        if event_type:
            statement = statement.where(alert_event == event_type)
        if search:
            statement = statement.where(or_(
                search in "alert",
                func.lower(alert_category).contains(search, autoescape=True),
                func.lower(alert_event).contains(search, autoescape=True),
                func.lower(alert_level).contains(search, autoescape=True),
            ))
        for row in session.execute(statement.order_by(OperationsAlertEvent.created_at.desc(), OperationsAlertEvent.id.desc()).limit(offset + limit)):
            events.append(AdminTimelineEventRead(
                id=row.id, source="alert", category=row.category,
                event=row.event, severity=row.level, created_at=row.created_at,
            ))
    if (
        source in {None, "trace"} and severity in {None, "unknown"} and worker_id is None
        and event_type in {None, "recorded"}
        and (not search or any(search in value for value in ("trace", "request", "recorded", "unknown")))
    ):
        statement = select(InteractionTrace.id, InteractionTrace.created_at)
        if lower:
            statement = statement.where(InteractionTrace.created_at >= lower)
        if upper:
            statement = statement.where(InteractionTrace.created_at <= upper)
        if trace_id:
            statement = statement.where(InteractionTrace.id == trace_id)
        if job_id:
            statement = statement.where(InteractionTrace.id.in_(select(InferenceJob.trace_id).where(InferenceJob.id == job_id)))
        for row in session.execute(statement.order_by(InteractionTrace.created_at.desc(), InteractionTrace.id.desc()).limit(offset + limit)):
            events.append(AdminTimelineEventRead(
                id=row.id, source="trace", category="request", event="recorded",
                severity="unknown", trace_id=row.id, created_at=row.created_at,
            ))
    def sort_key(event: AdminTimelineEventRead) -> tuple[datetime, int, str]:
        timestamp = event.created_at
        return (timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=UTC), event.id.int, event.source)
    events.sort(key=sort_key, reverse=True)
    if not current_user.is_admin:
        session.add(AdminOperationAuditEvent(
            actor_user_id=current_user.id, action="ops.worker_connection_history.read",
            target=worker_id[:96] if worker_id else "", result="success",
            confirmation_matched=False, redacted_summary="Worker connection events viewed", metadata_={},
        ))
        session.commit()
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-WMTEWI-Timeline-Version"] = "4"
    return events[offset:offset + limit]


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
    records = session.scalars(select(MemoryAtomRecord).where(
        MemoryAtomRecord.scope != "personal",
    ).order_by(MemoryAtomRecord.updated_at.desc()).limit(20)).all()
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
            prompt_sha256=sha256(record.system_prompt.encode("utf-8")).hexdigest(),
            content_sha256=persona_content_sha256(record),
            created_at=record.created_at,

            updated_at=record.updated_at,
        )
        for record in records
    ]


@app.get("/admin/persona/compare", response_model=AdminPersonaComparisonRead)
def compare_admin_persona(
    left: UUID,
    right: UUID,
    response: Response,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> AdminPersonaComparisonRead:
    left_version = session.get(PersonaVersion, left)
    right_version = session.get(PersonaVersion, right)
    if left_version is None or right_version is None:
        raise HTTPException(status_code=404, detail="Persona version not found")
    if left_version.persona_id != right_version.persona_id:
        raise HTTPException(status_code=400, detail="Persona identities must match")
    left_prompt, right_prompt = left_version.system_prompt, right_version.system_prompt
    if len(left_prompt) > 100_000 or len(right_prompt) > 100_000:
        raise HTTPException(status_code=413, detail="Persona prompt exceeds comparison limit")
    difference = "\n".join(unified_diff(
        left_prompt.splitlines(), right_prompt.splitlines(),
        fromfile=left_version.version, tofile=right_version.version, lineterm="",
    ))
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="persona.compare", target=f"{left}:{right}",
        result="success", confirmation_matched=False,
        redacted_summary="Persona versions compared", metadata_={},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return AdminPersonaComparisonRead(
        left_prompt=left_prompt, right_prompt=right_prompt, diff=difference,
    )


@app.get("/admin/persona/{version_id}/reviews", response_model=list[AdminPersonaReviewRead])
def list_admin_persona_reviews(
    version_id: UUID,
    response: Response,
    channel: Literal["web", "qq"],
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[PersonaReviewEvent]:
    if session.get(PersonaVersion, version_id) is None:
        raise HTTPException(status_code=404, detail="Persona version not found")
    rows = list(session.scalars(
        select(PersonaReviewEvent).where(
            PersonaReviewEvent.persona_version_id == version_id, PersonaReviewEvent.channel == channel,
        ).order_by(PersonaReviewEvent.revision.desc()).offset(offset).limit(50)
    ).all())
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="persona.review.read", target=str(version_id),
        result="success", confirmation_matched=False,
        redacted_summary="Persona review history viewed", metadata_={"channel": channel, "offset": offset},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return rows


@app.post("/admin/persona/{version_id}/reviews", response_model=AdminPersonaReviewRead, status_code=201)
def create_admin_persona_review(
    version_id: UUID,
    request: AdminPersonaReviewWrite,
    response: Response,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PersonaReviewEvent:
    verb = "APPROVE" if request.decision == "approved" else "REJECT"
    if request.confirmation_phrase != f"{verb} {request.channel.upper()} {version_id}":
        session.add(AdminOperationAuditEvent(
            actor_user_id=current_user.id, action="persona.review.create", target=str(version_id),
            result="rejected", confirmation_matched=False,
            redacted_summary="Persona review confirmation rejected", metadata_={"channel": request.channel},
        ))
        session.commit()
        raise HTTPException(status_code=422, detail="Confirmation phrase rejected")
    locked = session.execute(
        update(PersonaVersion).where(PersonaVersion.id == version_id).values(updated_at=PersonaVersion.updated_at)
    )
    if locked.rowcount != 1:
        session.rollback()
        raise HTTPException(status_code=404, detail="Persona version not found")
    version = session.get(PersonaVersion, version_id)
    if version is None:
        session.rollback()
        raise HTTPException(status_code=404, detail="Persona version not found")
    content_hash = persona_content_sha256(version)
    revision = session.scalar(select(func.max(PersonaReviewEvent.revision)).where(
        PersonaReviewEvent.persona_version_id == version_id, PersonaReviewEvent.channel == request.channel,
    )) or 0
    if content_hash != request.expected_content_sha256 or revision != request.expected_revision:
        session.rollback()
        raise HTTPException(status_code=409, detail="Persona content or review history changed; reload")
    event = PersonaReviewEvent(
        persona_version_id=version_id, channel=request.channel, revision=revision + 1,
        content_sha256=content_hash, decision=request.decision, note=request.note, actor_user_id=current_user.id,
    )
    session.add(event)
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="persona.review.create", target=str(version_id),
        result="success", confirmation_matched=True,
        redacted_summary="Persona review recorded",
        metadata_={"channel": request.channel, "decision": request.decision, "revision": revision + 1},
    ))
    session.commit()
    session.refresh(event)
    response.headers["Cache-Control"] = "no-store"
    return event


@app.get("/admin/evaluation-records", response_model=list[AdminEvaluationRecordRead])
def list_admin_evaluation_records(
    response: Response,
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminEvaluationRecordRead]:
    del current_user
    rows = session.execute(
        select(
            EvalRun.id, EvalRun.eval_name, EvalRun.model_version_label, EvalRun.dataset_id,
            EvalRun.eval_type, EvalRun.eval_mode, EvalRun.status, EvalRun.score, EvalRun.created_at, EvalRun.dispatch_meta,
        ).order_by(EvalRun.created_at.desc(), EvalRun.id.desc()).offset(offset).limit(50)
    ).all()
    response.headers["Cache-Control"] = "no-store"
    return [
        AdminEvaluationRecordRead(
            id=row.id, name=row.eval_name, model_version=row.model_version_label,
            dataset_id=row.dataset_id, eval_type=row.eval_type, eval_mode=row.eval_mode,
            status=row.status, score=row.score, created_at=row.created_at,
            protocol_mode=row.dispatch_meta.get("protocol_mode") if isinstance(row.dispatch_meta, dict) and row.dispatch_meta.get("protocol_mode") in ("system_only", "profile_only", "dual") else None,
            persona_version=row.dispatch_meta.get("persona_version") if isinstance(row.dispatch_meta, dict) and isinstance(row.dispatch_meta.get("persona_version"), str) else None,
            persona_sha256=row.dispatch_meta.get("persona_sha256") if isinstance(row.dispatch_meta, dict) and isinstance(row.dispatch_meta.get("persona_sha256"), str) else None,
            source_kind="reported_real_not_reverified" if isinstance(row.dispatch_meta, dict) and row.dispatch_meta.get("source_kind") == "reported_real_not_reverified" else None,
        )
        for row in rows
    ]


@app.get("/admin/evaluation-records/{run_id}/cases", response_model=list[AdminEvaluationCaseRead])
def list_admin_evaluation_cases(
    run_id: UUID,
    response: Response,
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[AdminEvaluationCaseRead]:
    if session.scalar(select(EvalRun.id).where(EvalRun.id == run_id)) is None:
        raise HTTPException(status_code=404, detail="Evaluation record not found")
    rows = session.execute(
        select(EvalCaseResult, InferenceJob.status, InferenceJob.trace_id)
        .outerjoin(InferenceJob, InferenceJob.id == EvalCaseResult.inference_job_id)
        .where(EvalCaseResult.eval_run_id == run_id)
        .order_by(EvalCaseResult.case_index, EvalCaseResult.id)
        .offset(offset).limit(50)
    ).all()
    result = []
    for case, job_status, trace_id in rows:
        usage = case.token_usage if isinstance(case.token_usage, dict) else {}
        metadata = case.result_metadata if isinstance(case.result_metadata, dict) else {}
        model = metadata.get("actual_model")
        source_trace_id = metadata.get("source_trace_id")
        try:
            source_trace = UUID(source_trace_id) if isinstance(source_trace_id, str) else None
        except ValueError:
            source_trace = None
        def token(key: str) -> int | None:
            value = usage.get(key)
            return value if type(value) is int and value >= 0 else None
        result.append(AdminEvaluationCaseRead(
            id=case.id, case_index=case.case_index, question=case.input,
            actual_response=case.actual_response, passed=case.passed, score=case.score,
            evaluation_method=case.evaluation_method, reason=case.reason,
            manual_score=case.manual_score, manual_note=case.manual_note,
            job_id=case.inference_job_id, job_status=job_status, trace_id=trace_id,
            provider=case.inference_provider, actual_model=model if isinstance(model, str) else None,
            prompt_tokens=token("prompt_tokens"), completion_tokens=token("completion_tokens"),
            total_tokens=token("total_tokens"),
            source_trace_id=source_trace,
            safety_ok=metadata.get("safety_ok") if type(metadata.get("safety_ok")) is bool else None,
        ))
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="local_model.eval.read", target=str(run_id),
        result="success", confirmation_matched=False,
        redacted_summary="Evaluation cases viewed", metadata_={"offset": offset},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/admin/evaluation-records/{run_id}/cases/{case_id}/reviews", response_model=list[AdminEvaluationReviewRead])
def list_admin_evaluation_reviews(
    run_id: UUID,
    case_id: UUID,
    response: Response,
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[EvalManualReview]:
    if session.scalar(select(EvalCaseResult.id).where(
        EvalCaseResult.id == case_id, EvalCaseResult.eval_run_id == run_id,
    )) is None:
        raise HTTPException(status_code=404, detail="Evaluation case not found")
    reviews = list(session.scalars(
        select(EvalManualReview).where(EvalManualReview.case_id == case_id)
        .order_by(EvalManualReview.revision.desc()).offset(offset).limit(50)
    ).all())
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="local_model.eval.review.read", target=str(case_id),
        result="success", confirmation_matched=False,
        redacted_summary="Evaluation review history viewed", metadata_={"offset": offset},
    ))
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return reviews


@app.post("/admin/evaluation-records/{run_id}/cases/{case_id}/reviews", response_model=AdminEvaluationReviewRead, status_code=201)
def create_admin_evaluation_review(
    run_id: UUID,
    case_id: UUID,
    request: AdminEvaluationReviewWrite,
    response: Response,
    current_user: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> EvalManualReview:
    # Serialize writers on the case row on PostgreSQL and on SQLite's write lock.
    locked = session.execute(
        update(EvalCaseResult)
        .where(EvalCaseResult.id == case_id, EvalCaseResult.eval_run_id == run_id)
        .values(updated_at=EvalCaseResult.updated_at)
    )
    if locked.rowcount != 1:
        session.rollback()
        raise HTTPException(status_code=404, detail="Evaluation case not found")
    revision = session.scalar(select(func.max(EvalManualReview.revision)).where(EvalManualReview.case_id == case_id)) or 0
    if revision != request.expected_revision:
        session.rollback()
        raise HTTPException(status_code=409, detail="Review history changed; reload before saving")
    review = EvalManualReview(
        case_id=case_id, revision=revision + 1, score=request.score,
        note=request.note, actor_user_id=current_user.id,
    )
    session.add(review)
    session.add(AdminOperationAuditEvent(
        actor_user_id=current_user.id, action="local_model.eval.review.create", target=str(case_id),
        result="success", confirmation_matched=False,
        redacted_summary="Evaluation review recorded", metadata_={"revision": revision + 1},
    ))
    session.commit()
    session.refresh(review)
    response.headers["Cache-Control"] = "no-store"
    return review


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
            select(Message).where(Message.session_id == record.id).order_by(*message_order_desc()).limit(1)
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
    trace_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AdminTraceRead]:
    del current_user
    if any(value is not None and value.utcoffset() is None for value in (since, until)):
        raise HTTPException(status_code=422, detail="Timestamps must include a timezone")
    if since is not None and until is not None and since > until:
        raise HTTPException(status_code=422, detail="Invalid time range")
    timing_keys = {
        "latency_ms",
        "total_chat_ms",
        "total_provider_ms",
        "local_worker_selection_ms",
        "knowledge_retrieval_ms",
        "memory_retrieval_ms",
        "embedding_ms",
        "context_build_ms",
    }
    statement = select(InteractionTrace)
    if trace_id is not None:
        statement = statement.where(InteractionTrace.id == trace_id)
    if since is not None:
        statement = statement.where(InteractionTrace.created_at >= since.astimezone(UTC))
    if until is not None:
        statement = statement.where(InteractionTrace.created_at <= until.astimezone(UTC))
    records = session.scalars(statement.order_by(InteractionTrace.created_at.desc(), InteractionTrace.id.desc()).limit(20)).all()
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
    if request.generation_id is not None:
        existing = _completed_user_message(session, session_id, request.generation_id, request.content)
        if existing is not None:
            return existing
    knowledge_reader = knowledge_service.for_user_chat(current_user.id, request.knowledge_document_id)
    selected = None
    if request.knowledge_document_id is not None:
        selected = next(iter(knowledge_reader.repository.list_active()), None)
        if selected is None:
            raise HTTPException(404, "文档不存在或版本已变更")
    try:
        if dependencies.settings.web_managed_models_enabled:
            router = web_models.managed_chat_router(
                request, router, current_user, session_id, selected.content if selected is not None else None,
            )
        else:
            if request.routing is not None or request.consent_once is not None or request.consent_revision is not None:
                raise HTTPException(409, "未启用多供应商模型")
            router = web_models.chat_router(request, router)
        selected_requires_chunks = selected is not None and not (
            isinstance(router, ManagedChatRouter)
            and router.options.mode == "EXTERNAL_ONLY"
            and "file" in router.scopes
        )
        result = await ChatService(session, router, knowledge_reader).chat(
            ChatRequest(
                channel="web",
                session_id=session_id,
                user_id=str(current_user.id),
                text=request.content,
                metadata=request.metadata,
                generation_id=request.generation_id,
                require_knowledge_sources=request.require_knowledge_sources or selected_requires_chunks,
            ),
            memory_owner=current_user.id,
            allow_knowledge_embedding=dependencies.personal_gte_available(knowledge_service),
        )
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (GTEMaintenanceError, GTEGateUnavailable):
        raise
    except ModelRoutingError as exc:
        raise HTTPException(exc.http_status or 503, detail=str(exc)) from exc
    except ProviderError as exc:
        if isinstance(router, ManagedChatRouter) and router.options.mode == "EXTERNAL_ONLY":
            if isinstance(exc, ProviderTimeoutError):
                raise HTTPException(504, "外部模型请求超时") from exc
            # An upstream authentication failure is not an expired WMTEWI session.
            status, detail = {
                401: (502, "外部模型密钥无效"),
                402: (402, "外部模型余额不足"),
                403: (502, "外部模型拒绝访问"),
                408: (504, "外部模型请求超时"),
                429: (429, "外部模型限流，请稍后再试"),
                504: (504, "外部模型请求超时"),
            }.get(exc.http_status, (502, str(exc)))
            raise HTTPException(status, detail=detail) from exc
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except IntegrityError:
        session.rollback()
        if request.generation_id is not None:
            existing = _completed_user_message(session, session_id, request.generation_id, request.content)
            if existing is not None:
                return existing
        raise

    if record.title is None:
        record.title = " ".join(request.content.split())[:40]
    record.updated_at = datetime.now(UTC)
    session.commit()
    existing = _completed_user_message(session, session_id, result.trace_id, request.content)
    if existing is None:
        raise HTTPException(status_code=500, detail="Chat persistence failed")
    return existing


def _message_inference(payload: dict) -> dict[str, str | int | bool | None] | None:
    timing = payload.get("timing", {})
    allowed = ("model_mode", "external_model", "external_analysis", "external_degraded", "routing_category",
               "routing_reason", "external_numeric_disagreement", "memory_injected_count",
               "knowledge_injected_count", "knowledge_unavailable")
    values = {key: timing[key] for key in allowed if key in timing and
              (timing[key] is None or isinstance(timing[key], (str, int, bool)))}
    if isinstance(payload.get("provider"), str):
        values["provider"] = payload["provider"]
    if isinstance(payload.get("model_id"), str):
        values["final_model"] = payload["model_id"]
    return values or None


def _completed_user_message(
    session: Session, session_id: str, trace_id: UUID, content: str,
) -> UserChatMessageResult | None:
    messages = session.scalars(select(Message).where(
        Message.session_id == session_id, Message.trace_id == trace_id,
    )).all()
    user_message = next((message for message in messages if message.role == "user"), None)
    assistant_message = next((message for message in messages if message.role == "assistant"), None)
    if user_message is None or assistant_message is None:
        return None
    if user_message.content != content:
        raise HTTPException(status_code=409, detail="Generation id already belongs to a different message")
    trace = session.get(InteractionTrace, trace_id)
    if trace is None:
        return None
    provider, mode = trace.payload.get("provider"), trace.payload.get("runtime_mode")
    if not isinstance(provider, str) or mode not in {"api", "local"}:
        raise HTTPException(status_code=500, detail="Chat trace is missing provider metadata")
    return UserChatMessageResult(
        session_id=session_id,
        user_message=UserMessageRead.model_validate(user_message),
        assistant_message=UserMessageRead.model_validate(
            {**UserMessageRead.model_validate(assistant_message).model_dump(),
             "knowledge_sources": trace.payload.get("knowledge_sources", []),
             "inference": _message_inference(trace.payload)},
        ),
        trace_id=trace_id,
        provider=provider,
        runtime_mode=mode,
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
    try:
        memory = MemoryService(session).create_candidate(candidate)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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
    request: WorkerRegisterRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> WorkerRegisterResponse:
    bound_worker_id = dependencies.resolve_bound_worker_id(authorization, session)
    if bound_worker_id is not None and bound_worker_id != request.worker_id:
        raise HTTPException(status_code=403, detail="Worker credential does not match the registration identity")
    if bound_worker_id is None and dependencies.settings.worker_bootstrap_new_only:
        session.add(WorkerNode(worker_id=request.worker_id, node_name=request.worker_id))
        try:
            session.flush()
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail="Worker identity is already registered") from exc
    server_time = datetime.now(UTC)
    service = WorkerRegistryService(session)
    worker = service.register(request, server_time)
    worker_token = service.issue_worker_token(request.worker_id)
    session.commit()
    return WorkerRegisterResponse(
        worker=worker,
        heartbeat_interval_seconds=dependencies.settings.worker_heartbeat_timeout_seconds // 3,
        server_time=server_time,
        worker_token=worker_token,
    )


@app.post("/api/workers/{worker_id}/heartbeat", response_model=WorkerHeartbeatResponse)
def heartbeat_worker(
    worker_id: str,
    request: WorkerHeartbeatRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> WorkerHeartbeatResponse:
    _require_bound_worker(authorization, worker_id, session)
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
def list_workers(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> list[WorkerInfo]:
    bound_worker_id = dependencies.resolve_bound_worker_id(authorization, session)
    registry = WorkerRegistryService(session)
    if bound_worker_id is not None:
        try:
            return [registry.get(bound_worker_id)]
        except WorkerNotFoundError:
            return []
    return registry.list()


@app.get("/api/workers/{worker_id}", response_model=WorkerInfo)
def get_worker(
    worker_id: str,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> WorkerInfo:
    _require_bound_worker(authorization, worker_id, session)
    try:
        return WorkerRegistryService(session).get(worker_id)
    except WorkerNotFoundError:
        raise HTTPException(status_code=404, detail="Worker not found") from None


@app.post(
    "/api/workers/{worker_id}/control-tasks/claim",
    response_model=WorkerControlTaskDispatch,
    status_code=200,
    summary="Claim the Worker's next bounded control task",
    description="Requires a per-Worker credential bound to the path identity. Returns 204 when no task is available.",
)
def claim_worker_control_task(
    worker_id: str,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> WorkerControlTaskDispatch | Response:
    _require_bound_worker(authorization, worker_id, session, require_bound_identity=True)
    task = WorkerControlTaskService(session).claim(worker_id)
    session.commit()
    if task is None:
        return Response(status_code=204)
    return WorkerControlTaskDispatch(
        task_id=task.id,
        worker_id=task.worker_id,
        action=task.action,
        capability=task.capability,
        idempotency_key=task.idempotency_key,
        expires_at=task.expires_at,
    )


@app.post(
    "/api/workers/{worker_id}/control-tasks/{task_id}/result",
    response_model=WorkerControlTaskRead,
    summary="Acknowledge a Worker control task result",
    description="Accepts only a terminal result and a fixed error category; raw logs and shell output are not accepted.",
)
def complete_worker_control_task(
    worker_id: str,
    task_id: UUID,
    request: WorkerControlTaskResultRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> WorkerControlTaskRead:
    _require_bound_worker(authorization, worker_id, session, require_bound_identity=True)
    try:
        task = WorkerControlTaskService(session).complete(worker_id, task_id, request)
    except WorkerControlConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    session.commit()
    return task_read(task)


@app.post("/api/inference/jobs/claim", response_model=InferenceJobClaim)
def claim_inference_job(
    request: InferenceJobClaimRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobClaim | Response:
    return _claim_inference_job(request, authorization, session)


@app.post("/api/inference/jobs/{job_id}/claim", response_model=InferenceJobClaim)
def claim_specific_inference_job(
    job_id: UUID,
    request: InferenceJobClaimRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobClaim | Response:
    return _claim_inference_job(request, authorization, session, job_id=job_id)


@app.post("/api/inference/jobs/{job_id}/claim-exact-only", response_model=InferenceJobClaim)
def claim_exact_only_inference_job(
    job_id: UUID,
    request: InferenceJobClaimRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobClaim | Response:
    return _claim_inference_job(request, authorization, session, job_id=job_id, exact_only=True)


@app.get("/api/workers/{worker_id}/r12c10-jobs", response_model=list[UUID])
def list_r12c10_jobs(
    worker_id: str,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> list[UUID]:
    if dependencies.settings.app_env != "test":
        raise HTTPException(status_code=404, detail="Not found")
    _require_bound_worker(authorization, worker_id, session, require_bound_identity=True)
    return InferenceJobService(session).list_r12c10_jobs(worker_id)


@app.get("/api/inference/jobs/{job_id}/exact-only", response_model=InferenceJobInfo)
def read_exact_only_inference_job(
    job_id: UUID,
    worker_id: str = Query(min_length=1, max_length=128),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobInfo:
    _require_bound_worker(authorization, worker_id, session, require_bound_identity=True)
    job = session.get(InferenceJob, job_id)
    if job is None or job.target_worker_id != worker_id or job.job_type != EXACT_ONLY_JOB_TYPE:
        raise HTTPException(status_code=404, detail="Inference job not found")
    return InferenceJobService(session).get(job_id)


@app.get("/api/inference/jobs/{job_id}", response_model=InferenceJobInfo)
def read_inference_job(
    job_id: UUID,
    worker_id: str = Query(min_length=1, max_length=128),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobInfo:
    """Worker status poll used to detect job cancellation mid-generation."""
    _require_bound_worker(authorization, worker_id, session, require_bound_identity=True)
    job = session.get(InferenceJob, job_id)
    if job is None or job.target_worker_id != worker_id:
        raise HTTPException(status_code=404, detail="Inference job not found")
    return InferenceJobService(session).get(job_id)


def _claim_inference_job(
    request: InferenceJobClaimRequest, authorization: str | None, session: Session, *, job_id: UUID | None = None,
    exact_only: bool = False,
) -> InferenceJobClaim | Response:
    _require_bound_worker(
        authorization,
        request.worker_id,
        session,
        require_bound_identity=True,
    )
    try:
        worker = WorkerRegistryService(session).get(request.worker_id)
    except WorkerNotFoundError:
        return Response(status_code=204)
    if (
        not worker.enabled
        or worker.effective_status.value != "ONLINE"
        or WorkerCapability.LLM_INFERENCE not in worker.capabilities
        or (worker.loaded_model is None and not web_models.is_pool(worker))
    ):
        return Response(status_code=204)
    service = (InferenceJobService(session, lease_seconds=dependencies.settings.local_worker_job_lease_seconds)
               if web_models.is_pool(worker) else InferenceJobService(session))
    job = service.claim(request.worker_id, job_id=job_id, exact_only=exact_only)
    if job is None:
        session.commit()
        return Response(status_code=204)
    session.commit()
    return job


@app.post("/api/inference/jobs/{job_id}/complete", response_model=InferenceJobInfo)
def complete_inference_job(
    job_id: UUID,
    request: InferenceJobCompleteRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobInfo:
    _require_bound_worker(
        authorization,
        request.worker_id,
        session,
        require_bound_identity=True,
    )
    try:
        job = InferenceJobService(session, scope_claim_validation_expiry=True).complete(job_id, request)
    except InferenceJobNotFoundError:
        raise HTTPException(status_code=404, detail="Inference job not found") from None
    except InferenceJobLeaseError:
        raise HTTPException(status_code=409, detail="Inference job lease is invalid") from None
    session.commit()
    return job


@app.post("/api/inference/jobs/{job_id}/fail", response_model=InferenceJobInfo)
def fail_inference_job(
    job_id: UUID,
    request: InferenceJobFailRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> InferenceJobInfo:
    _require_bound_worker(
        authorization,
        request.worker_id,
        session,
        require_bound_identity=True,
    )
    try:
        job = InferenceJobService(session, scope_claim_validation_expiry=True).fail(job_id, request)
    except InferenceJobNotFoundError:
        raise HTTPException(status_code=404, detail="Inference job not found") from None
    except InferenceJobLeaseError:
        raise HTTPException(status_code=409, detail="Inference job lease is invalid") from None
    session.commit()
    return job


def _training_error(error: Exception) -> HTTPException:
    if isinstance(error, TrainingNotFoundError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, TrainingLeaseError):
        return HTTPException(status_code=409, detail=str(error))
    return HTTPException(status_code=422, detail=str(error))



@app.post("/admin/local-model/training-jobs/{job_id}/authorize-canary", response_model=TrainingJobRead)
def authorize_canary_training_job(request: CanaryAuthorizeRequest, job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).authorize_canary_execution(job_id, request, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/admin/local-model/training-jobs/{job_id}/revoke-canary", response_model=TrainingJobRead)
def revoke_canary_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).revoke_canary_execution(job_id, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/admin/local-model/training-jobs/real", response_model=TrainingJobRead, status_code=201)
def create_real_training_job(request: RealTrainingJobCreate, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).create_real_training_job(request, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/admin/local-model/training-jobs/{job_id}/approve", response_model=TrainingJobRead)
def approve_real_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).approve_training_job(job_id, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/admin/local-model/training-jobs/{job_id}/queue", response_model=TrainingJobRead)
def queue_real_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).queue_training_job(job_id, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/admin/local-model/training-jobs/{job_id}/recover", response_model=TrainingJobRead)
def recover_real_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).recover_training_job(job_id, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/admin/local-model/training-jobs/{job_id}/expire", response_model=TrainingJobRead)
def expire_real_training_job(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> TrainingJobRead:
    try:
        result = TrainingOrchestrationService(session).expire_training_job(job_id, current_user)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.get("/admin/local-model/training-jobs/{job_id}/metrics", response_model=list[TrainingMetricRead])
def get_training_job_metrics(job_id: UUID, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[TrainingMetricRead]:
    del current_user
    try:
        return TrainingOrchestrationService(session).training_metrics(job_id)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error



@app.get("/admin/local-model/training-adapters", response_model=list[AdapterArtifactRead])
def list_training_adapters(current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> list[AdapterArtifactRead]:
    del current_user
    return TrainingOrchestrationService(session).adapter_artifacts()



@app.get("/admin/local-model/training-adapters/{artifact_id}", response_model=AdapterArtifactRead)
def get_training_adapter(artifact_id: str, current_user: User = Depends(dependencies.require_current_admin_user), session: Session = Depends(get_session)) -> AdapterArtifactRead:
    del current_user
    try:
        return TrainingOrchestrationService(session).adapter_artifact(artifact_id)
    except TrainingNotFoundError as error:
        raise _training_error(error) from error



def _resolve_training_worker(authorization: str | None, session: Session, worker_id: str) -> str:
    """Resolve a per-worker identity for training routes and bind it to the request.

    Training is identity-bound: the shared service token carries no worker
    identity, so it is rejected. The caller must present a per-worker credential
    whose ``worker_id`` matches the requested ``worker_id``.
    """
    bound_worker = dependencies.resolve_bound_worker_id(authorization, session)
    if bound_worker is None:
        raise HTTPException(status_code=403, detail="训练任务需要 per-worker 凭据")
    if bound_worker != worker_id:
        raise HTTPException(status_code=403, detail="Worker 身份与请求 worker_id 不一致")
    return bound_worker



@app.get("/api/training/jobs", response_model=list[TrainingJobRead])
def list_training_jobs_for_worker(
    worker_id: str,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> list[TrainingJobRead]:
    bound = _resolve_training_worker(authorization, session, worker_id)
    try:
        return TrainingOrchestrationService(session).list_authorized_jobs(bound)
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error



@app.post("/api/training/jobs/claim", response_model=TrainingJobClaim)
def claim_training_job(
    worker_id: str,
    training_job_id: UUID = Query(...),
    max_steps_limit: int | None = Query(default=None, ge=1, le=MAX_TRAINING_STEPS),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> TrainingJobClaim:
    bound = _resolve_training_worker(authorization, session, worker_id)
    try:
        claim = TrainingOrchestrationService(session).claim(
            bound, training_job_id, max_steps_limit=max_steps_limit, enforce_worker_budget=True,
        )
    except (TrainingNotFoundError, TrainingValidationError) as error:
        raise _training_error(error) from error
    session.commit()
    return claim



@app.post("/api/training/jobs/{job_id}/start", response_model=TrainingJobRead)
def start_training_job(
    job_id: UUID,
    request: TrainingStartRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> TrainingJobRead:
    bound = _resolve_training_worker(authorization, session, request.worker_id)
    try:
        result = TrainingOrchestrationService(session).start(job_id, request, bound)
    except (TrainingNotFoundError, TrainingValidationError, TrainingLeaseError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/api/training/jobs/{job_id}/progress", response_model=TrainingJobRead)
def report_training_job_progress(
    job_id: UUID,
    request: TrainingProgressRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> TrainingJobRead:
    bound = _resolve_training_worker(authorization, session, request.worker_id)
    try:
        result = TrainingOrchestrationService(session).report_progress(job_id, request, bound)
    except (TrainingNotFoundError, TrainingValidationError, TrainingLeaseError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/api/training/jobs/{job_id}/complete", response_model=TrainingJobRead)
def complete_training_job(
    job_id: UUID,
    request: TrainingCompleteRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> TrainingJobRead:
    bound = _resolve_training_worker(authorization, session, request.worker_id)
    try:
        result = TrainingOrchestrationService(session).complete(job_id, request, bound)
    except (TrainingNotFoundError, TrainingValidationError, TrainingLeaseError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/api/training/jobs/{job_id}/fail", response_model=TrainingJobRead)
def fail_training_job(
    job_id: UUID,
    request: TrainingFailRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> TrainingJobRead:
    bound = _resolve_training_worker(authorization, session, request.worker_id)
    try:
        result = TrainingOrchestrationService(session).fail(job_id, request, bound)
    except (TrainingNotFoundError, TrainingValidationError, TrainingLeaseError) as error:
        raise _training_error(error) from error
    session.commit()
    return result



@app.post("/api/training/jobs/{job_id}/adapter", response_model=AdapterArtifactRead, status_code=201)
def register_training_adapter(
    job_id: UUID,
    request: AdapterRegisterRequest,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> AdapterArtifactRead:
    bound = _resolve_training_worker(authorization, session, request.worker_id)
    try:
        result = TrainingOrchestrationService(session).register_adapter(job_id, request, bound)
    except (TrainingNotFoundError, TrainingValidationError, TrainingLeaseError) as error:
        raise _training_error(error) from error
    session.commit()
    return result
