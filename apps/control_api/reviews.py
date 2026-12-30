import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from apps.control_api.dependencies import get_provider_router, get_session
from packages.knowledge.service import KnowledgeService
from packages.persistence.models import (
    R12ReviewCandidate,
    R12ReviewDecision,
    R12ReviewEvent,
    R12ReviewMessageRef,
    R12ReviewMode,
    R12ReviewOutbox,
    R12PreferenceAnalysis,
    R12PreferenceConfig,
    R12PreferenceEvidence,
    R12PreferenceEvalRun,
    R12PreferenceScope,
    R12PreferenceVersion,
    R12ReviewFeedback,
    R12Reviewer,
    R12TrainingDataset,
    R12TrainingSample,
    User,
)
from packages.reviews.evaluation import run_fixed_evaluation
from packages.providers.router import ProviderRouter
from packages.reviews.generation import ProviderRouterReviewCandidateGenerator, ReviewCandidateGenerator
from packages.reviews.preferences import (
    RANKER_VERSION,
    approve_global_signal,
    ensure_config,
    rollback_preference_scope,
    revoke_preference_scope,
)
from packages.reviews.schemas import (
    ReviewCommandRead,
    ReviewCommandRequest,
    ReviewDecisionRead,
    ReviewDecisionWrite,
    ReviewEventIngestRead,
    ReviewEventIngestRequest,
    ReviewEventRead,
    ReviewModeRead,
    ReviewModeWrite,
    ReviewOutboxClaimItem,
    ReviewOutboxClaimRead,
    ReviewOutboxClaimRequest,
    ReviewOutboxRead,
    ReviewOutboxResultRequest,
    ReviewProactiveCreate,
    ReviewReviewerRead,
    ReviewReviewerWrite,
    ReviewSendPolicyRead,
    ReviewSendPolicyRequest,
    PreferenceConfigRead,
    PreferenceConfigWrite,
    PreferenceEvaluationRunRead,
    PreferenceEvaluationRunRequest,
    PreferenceFeedbackRead,
    PreferenceGlobalApprovalRequest,
    PreferenceProfileRead,
    PreferenceRollbackRequest,
    TrainingDatasetExportRead,
    TrainingDatasetFreezeRequest,
    TrainingDatasetRead,
    TrainingSampleDecisionWrite,
    TrainingSampleRead,
)
from packages.reviews.training import (
    approve_training_sample,
    export_training_dataset,
    freeze_training_dataset,
    training_sample_read,
)
from packages.reviews.service import (
    ReviewError,
    claim_outbox,
    create_proactive_review_event,
    decide_review,
    expire_review_events,
    generate_review_candidates,
    ingest_onebot_event,
    mark_outbox_result,
    onebot_text,
    retry_failed_outbox,
    resolve_review_mode,
    set_review_mode,
)

router = APIRouter(tags=["r12-review"])


def get_review_candidate_generator(
    provider_router: ProviderRouter = Depends(get_provider_router),
) -> ReviewCandidateGenerator:
    return ProviderRouterReviewCandidateGenerator(provider_router)


def _review_error(error: ReviewError) -> HTTPException:
    status_code = {
        "review_event_not_found": 404,
        "outbox_not_found": 404,
        "review_already_decided": 409,
        "review_not_ready": 409,
        "review_expired": 409,
        "four_valid_candidates_required": 409,
        "training_only_cannot_send": 409,
        "decision_cannot_be_sent": 409,
        "silence_only_valid_for_proactive_event": 409,
        "proactive_review_disabled": 409,
        "outbox_not_in_flight": 409,
        "outbox_retry_not_safe": 409,
        "outbox_result_conflict": 409,
        "outbox_message_id_conflict": 409,
    }.get(error.code, 422)
    return HTTPException(status_code=status_code, detail=error.code)


def _event_read(session: Session, event: R12ReviewEvent, include_context: bool) -> ReviewEventRead:
    candidates = list(
        session.scalars(
            select(R12ReviewCandidate)
            .where(R12ReviewCandidate.review_event_id == event.id)
            .order_by(R12ReviewCandidate.generation, R12ReviewCandidate.display_order)
        )
    )
    decision = session.scalar(
        select(R12ReviewDecision).where(R12ReviewDecision.review_event_id == event.id)
    )
    outbox = session.scalar(
        select(R12ReviewOutbox)
        .where(
            R12ReviewOutbox.review_event_id == event.id,
            R12ReviewOutbox.decision_id.is_not(None),
        )
        .order_by(R12ReviewOutbox.created_at.desc())
        .limit(1)
    )
    return ReviewEventRead(
        id=event.id,
        connection_identity=event.connection_identity,
        event_type=event.event_type,
        message_type=event.message_type,
        session_id=event.session_id,
        target_id=event.target_id,
        message_id=event.message_id,
        input_text=event.input_text,
        status=event.status,
        is_proactive=event.is_proactive,
        proactive_intent=event.proactive_intent,
        persona_id=event.persona_id,
        persona_version=event.persona_version,
        model_version=event.model_version,
        generation_parameters=event.generation_parameters,
        created_at=event.created_at.isoformat(),
        candidates=[
            {
                "id": item.id,
                "generation": item.generation,
                "source_order": item.source_order,
                "display_order": item.display_order,
                "content": item.content,
                "model_version": item.model_version,
                "preference_score": item.preference_score,
                "ranking_reasons": item.ranking_reasons or [],
                "ranker_version": item.ranker_version,
                "is_valid": item.is_valid,
                "invalid_reason": item.invalid_reason,
            }
            for item in candidates
        ],
        decision=(
            {
                "id": decision.id,
                "decision_kind": decision.decision_kind,
                "candidate_id": decision.candidate_id,
                "final_text": decision.final_text,
                "send_requested": decision.send_requested,
                "created_at": decision.created_at.isoformat(),
            }
            if decision
            else None
        ),
        outbox=(
            {
                "id": outbox.id,
                "target_type": outbox.target_type,
                "target_id": outbox.target_id,
                "message_class": outbox.message_class,
                "status": outbox.status,
                "attempt_count": outbox.attempt_count,
                "error_code": outbox.error_code,
                "external_message_id": outbox.external_message_id,
                "created_at": outbox.created_at.isoformat(),
            }
            if outbox
            else None
        ),
        context_snapshot=event.context_snapshot if include_context else None,
    )


@router.get("/admin/r12/reviews/modes", response_model=list[ReviewModeRead])
def list_review_modes(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[ReviewModeRead]:
    rows = session.scalars(select(R12ReviewMode).order_by(R12ReviewMode.scope_key))
    return [
        ReviewModeRead(
            scope_type=row.scope_type,
            scope_id=row.scope_id,
            mode=row.mode,
            passive_enabled=row.passive_enabled,
            proactive_enabled=row.proactive_enabled,
        )
        for row in rows
    ]


@router.put("/admin/r12/reviews/modes", response_model=ReviewModeRead)
def write_review_mode(
    request: ReviewModeWrite,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> ReviewModeRead:
    try:
        row = set_review_mode(
            session,
            scope_type=request.scope_type,
            scope_id=request.scope_id,
            mode=request.mode,
            passive_enabled=request.passive_enabled,
            proactive_enabled=request.proactive_enabled,
            actor_user_id=actor.id,
        )
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="review_mode_conflict") from exc
    return ReviewModeRead(
        scope_type=row.scope_type,
        scope_id=row.scope_id,
        mode=row.mode,
        passive_enabled=row.passive_enabled,
        proactive_enabled=row.proactive_enabled,
    )


@router.get("/admin/r12/reviews", response_model=list[ReviewEventRead])
def list_review_events(
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[ReviewEventRead]:
    query = select(R12ReviewEvent).order_by(R12ReviewEvent.created_at.desc(), R12ReviewEvent.id)
    if status is not None:
        query = query.where(R12ReviewEvent.status == status)
    rows = session.scalars(query.offset(offset).limit(limit))
    return [_event_read(session, event, include_context=False) for event in rows]


@router.post("/admin/r12/reviews/proactive", response_model=ReviewEventRead, status_code=202)
async def create_proactive_review(
    request: ReviewProactiveCreate,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
    generator: ReviewCandidateGenerator = Depends(get_review_candidate_generator),
    knowledge_service: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> ReviewEventRead:
    try:
        event, _, error = create_proactive_review_event(
            session,
            connection_identity=request.connection_identity,
            target_type=request.target_type,
            target_id=request.target_id,
            idempotency_key=request.idempotency_key,
            intent=request.intent,
        )
        if event.status == "pending":
            _, error = await generate_review_candidates(
                session,
                event.id,
                generator,
                knowledge_service=knowledge_service,
            )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    return _event_read(session, event, include_context=True)


@router.get("/admin/r12/reviews/{event_id}", response_model=ReviewEventRead)
def get_review_event(
    event_id: UUID,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> ReviewEventRead:
    event = session.get(R12ReviewEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="review_event_not_found")
    return _event_read(session, event, include_context=True)


@router.post("/admin/r12/reviews/outbox/{outbox_id}/retry", response_model=ReviewOutboxRead, status_code=202)
def retry_review_outbox(
    outbox_id: UUID,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> ReviewOutboxRead:
    try:
        row = retry_failed_outbox(session, outbox_id=outbox_id)
    except ReviewError as exc:
        raise _review_error(exc) from exc
    return ReviewOutboxRead(
        id=row.id,
        target_type=row.target_type,
        target_id=row.target_id,
        message_class=row.message_class,
        status=row.status,
        attempt_count=row.attempt_count,
        error_code=row.error_code,
        external_message_id=row.external_message_id,
        created_at=row.created_at.isoformat(),
    )


@router.post("/admin/r12/reviews/{event_id}/regenerate", response_model=ReviewEventRead, status_code=202)
async def regenerate_review_candidates(
    event_id: UUID,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
    generator: ReviewCandidateGenerator = Depends(get_review_candidate_generator),
    knowledge_service: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> ReviewEventRead:
    event = session.get(R12ReviewEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="review_event_not_found")
    try:
        await generate_review_candidates(
            session,
            event.id,
            generator,
            knowledge_service=knowledge_service,
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    return _event_read(session, event, include_context=True)


@router.post("/admin/r12/reviews/{event_id}/decision", response_model=ReviewDecisionRead)
def submit_review_decision(
    event_id: UUID,
    request: ReviewDecisionWrite,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> ReviewDecisionRead:
    try:
        decision, _ = decide_review(
            session,
            event_id=event_id,
            decision_kind=request.decision_kind,
            candidate_order=request.candidate_order,
            final_text=request.final_text,
            send=request.send,
            actor_user_id=actor.id,
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="review_already_decided") from exc
    return ReviewDecisionRead(
        id=decision.id,
        decision_kind=decision.decision_kind,
        candidate_id=decision.candidate_id,
        final_text=decision.final_text,
        send_requested=decision.send_requested,
        created_at=decision.created_at.isoformat(),
    )


@router.get("/admin/r12/reviewers", response_model=list[ReviewReviewerRead])
def list_reviewers(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[ReviewReviewerRead]:
    rows = session.scalars(select(R12Reviewer).order_by(R12Reviewer.connection_identity, R12Reviewer.qq_user_id))
    return [
        ReviewReviewerRead(
            connection_identity=row.connection_identity,
            qq_user_id=row.qq_user_id,
            is_active=row.is_active,
            created_at=row.created_at.isoformat(),
        )
        for row in rows
    ]


@router.post("/admin/r12/reviewers", response_model=ReviewReviewerRead)
def add_reviewer(
    request: ReviewReviewerWrite,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> ReviewReviewerRead:
    row = session.scalar(
        select(R12Reviewer).where(
            R12Reviewer.connection_identity == request.connection_identity,
            R12Reviewer.qq_user_id == request.qq_user_id,
        )
    )
    if row is None:
        row = R12Reviewer(
            connection_identity=request.connection_identity,
            qq_user_id=request.qq_user_id,
            created_by_user_id=actor.id,
        )
        session.add(row)
    row.is_active = request.is_active
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="reviewer_conflict") from exc
    return ReviewReviewerRead(
        connection_identity=row.connection_identity,
        qq_user_id=row.qq_user_id,
        is_active=row.is_active,
        created_at=row.created_at.isoformat(),
    )


@router.delete("/admin/r12/reviewers/{connection_identity}/{qq_user_id}", status_code=204)
def remove_reviewer(
    connection_identity: str,
    qq_user_id: str,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> None:
    row = session.scalar(
        select(R12Reviewer).where(
            R12Reviewer.connection_identity == connection_identity,
            R12Reviewer.qq_user_id == qq_user_id,
        )
    )
    if row is not None:
        row.is_active = False
        session.commit()


@router.post("/channels/qq/review/events", response_model=ReviewEventIngestRead, status_code=202)
async def ingest_review_event(
    request: ReviewEventIngestRequest,
    _: None = Depends(dependencies.require_qq_channel_authorization),
    session: Session = Depends(get_session),
    generator: ReviewCandidateGenerator = Depends(get_review_candidate_generator),
    knowledge_service: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> ReviewEventIngestRead:
    try:
        event, action, error = ingest_onebot_event(session, request.connection_identity, request.event)
        if event is not None and event.status in {"pending", "generating"}:
            _, error = await generate_review_candidates(
                session,
                event.id,
                generator,
                knowledge_service=knowledge_service,
            )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="review_event_conflict") from exc
    return ReviewEventIngestRead(
        action=action,
        review_event_id=event.id if event else None,
        status=event.status if event else action,
        generation_error=error,
    )


@router.post("/channels/qq/review/send-policy", response_model=ReviewSendPolicyRead)
def review_send_policy(
    request: ReviewSendPolicyRequest,
    _: None = Depends(dependencies.require_qq_channel_authorization),
    session: Session = Depends(get_session),
) -> ReviewSendPolicyRead:
    mode = resolve_review_mode(session, request.target_type, request.target_id)
    mode_name = mode.mode if mode is not None else "off"
    return ReviewSendPolicyRead(blocked=mode_name != "off", mode=mode_name)


def _command_content(event) -> tuple[str | None, str | None]:
    reply_id = None
    if isinstance(event.message, list):
        pieces: list[str] = []
        for segment in event.message:
            if segment.type == "text":
                pieces.append(str(segment.data.get("text", "")))
            elif segment.type == "reply":
                raw_id = segment.data.get("id")
                if raw_id is not None:
                    reply_id = str(raw_id)
        content = "".join(pieces).strip()
    else:
        content = onebot_text(event)
    cq_reply_id = None
    if reply_id is None and isinstance(event.raw_message, str):
        match = re.match(r"^\[CQ:reply,id=([^\],\s]+)\]", event.raw_message)
        if match is not None:
            cq_reply_id = match.group(1)
    elif reply_id is not None and isinstance(event.raw_message, str):
        match = re.match(r"^\[CQ:reply,id=([^\],\s]+)\]", event.raw_message)
        if match is not None:
            cq_reply_id = match.group(1)
    if cq_reply_id is not None:
        if reply_id is None:
            reply_id = cq_reply_id
        elif cq_reply_id != reply_id:
            reply_id = ""
    return content, reply_id


def _queue_reviewer_ack(
    session: Session,
    *,
    request: ReviewCommandRequest,
    reviewer_id: str,
    review_event_id: UUID | None,
    content: str,
    suffix: str,
) -> None:
    event = request.event
    session.add(
        R12ReviewOutbox(
            idempotency_key=f"r12-review-command:{request.connection_identity}:{event.message_id}:{suffix}",
            connection_identity=request.connection_identity,
            review_event_id=review_event_id,
            target_type="private",
            target_id=reviewer_id,
            message_class="system",
            content=content,
            status="pending",
        )
    )
    session.commit()


@router.post("/channels/qq/review/commands", response_model=ReviewCommandRead)
def review_command(
    request: ReviewCommandRequest,
    _: None = Depends(dependencies.require_qq_channel_authorization),
    session: Session = Depends(get_session),
    generator: ReviewCandidateGenerator = Depends(get_review_candidate_generator),
) -> ReviewCommandRead:
    event = request.event
    if (
        event.post_type != "message"
        or event.message_type != "private"
        or event.user_id is None
        or event.message_id is None
    ):
        return ReviewCommandRead(action="ignored", status="ignored")
    reviewer_id = str(event.user_id)
    reviewer = session.scalar(
        select(R12Reviewer).where(
            R12Reviewer.connection_identity == request.connection_identity,
            R12Reviewer.qq_user_id == reviewer_id,
            R12Reviewer.is_active.is_(True),
        )
    )
    if reviewer is None:
        return ReviewCommandRead(action="unauthorized", status="unauthorized")
    content, reply_id = _command_content(event)
    if not content:
        return ReviewCommandRead(action="ignored", status="ignored")

    if content.casefold() in {"待审", "待审核"}:
        expire_review_events(session, connection_identity=request.connection_identity)
        pending = list(
            session.scalars(
                select(R12ReviewEvent)
                .where(
                    R12ReviewEvent.connection_identity == request.connection_identity,
                    R12ReviewEvent.status == "review_pending",
                )
                .order_by(R12ReviewEvent.created_at)
                .limit(10)
            )
        )
        if pending:
            for item in pending:
                _queue_reviewer_ack(
                    session,
                    request=request,
                    reviewer_id=reviewer_id,
                    review_event_id=item.id,
                    content=f"待审核 {item.id}: {item.message_type} / {item.input_text[:300]}",
                    suffix=f"pending:{item.id}",
                )
        else:
            _queue_reviewer_ack(
                session,
                request=request,
                reviewer_id=reviewer_id,
                review_event_id=None,
                content="当前没有待审核任务。",
                suffix="pending:none",
            )
        return ReviewCommandRead(action="list", status="queued", message=f"{len(pending)}")

    reference = None
    if reply_id:
        reference = session.scalar(
            select(R12ReviewMessageRef).where(
                R12ReviewMessageRef.connection_identity == request.connection_identity,
                R12ReviewMessageRef.message_id == reply_id,
                R12ReviewMessageRef.reviewer_qq_user_id == reviewer_id,
            )
        )
    match = re.fullmatch(r"选择\s+([0-9a-fA-F-]{36})\s+([1-4])", content)
    if match:
        review_id, order = UUID(match.group(1)), int(match.group(2))
        decision_kind, candidate_order, final_text, action = "candidate", order, None, "selected"
    elif reference is not None and content in {"1", "2", "3", "4"}:
        review_id, candidate_order, final_text, decision_kind, action = (
            reference.review_event_id,
            int(content),
            None,
            "candidate",
            "selected",
        )
    else:
        free_match = re.fullmatch(r"最终\s+([0-9a-fA-F-]{36})\s+(.+)", content, flags=re.DOTALL)
        edit_match = re.fullmatch(r"编辑\s+([0-9a-fA-F-]{36})\s+([1-4])\s+(.+)", content, flags=re.DOTALL)
        no_send_match = re.fullmatch(r"不发送\s+([0-9a-fA-F-]{36})", content)
        silence_match = re.fullmatch(r"保持沉默\s+([0-9a-fA-F-]{36})", content)
        if free_match:
            review_id, candidate_order, final_text, decision_kind, action = (
                UUID(free_match.group(1)),
                None,
                free_match.group(2).strip(),
                "free_text",
                "free_text",
            )
        elif edit_match:
            review_id, candidate_order, final_text, decision_kind, action = (
                UUID(edit_match.group(1)),
                int(edit_match.group(2)),
                edit_match.group(3).strip(),
                "edited",
                "edited",
            )
        elif no_send_match:
            review_id, candidate_order, final_text, decision_kind, action = (
                UUID(no_send_match.group(1)),
                None,
                None,
                "not_send",
                "not_send",
            )
        elif silence_match:
            review_id, candidate_order, final_text, decision_kind, action = (
                UUID(silence_match.group(1)),
                None,
                None,
                "silence",
                "silence",
            )
        elif reference is not None and content:
            review_id, candidate_order, final_text, decision_kind, action = (
                reference.review_event_id,
                None,
                content,
                "free_text",
                "free_text",
            )
        else:
            return ReviewCommandRead(action="ignored", status="unsupported_command")

    try:
        decision, created = decide_review(
            session,
            event_id=review_id,
            decision_kind=decision_kind,
            candidate_order=candidate_order,
            final_text=final_text,
            send=decision_kind in {"candidate", "free_text", "edited"},
            reviewer_qq_user_id=reviewer_id,
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="review_already_decided") from exc
    if created:
        _queue_reviewer_ack(
            session,
            request=request,
            reviewer_id=reviewer_id,
            review_event_id=review_id,
            content=f"审核决定已记录：{decision.decision_kind}；状态 {decision.review_event_id}",
            suffix=str(decision.id),
        )
    return ReviewCommandRead(
        action=action,
        review_event_id=review_id,
        status="decided",
        message="decision_recorded",
    )


@router.post("/channels/qq/review/outbox/claim", response_model=ReviewOutboxClaimRead)
def claim_review_outbox(
    request: ReviewOutboxClaimRequest,
    _: None = Depends(dependencies.require_qq_channel_authorization),
    session: Session = Depends(get_session),
) -> ReviewOutboxClaimRead:
    rows = claim_outbox(
        session,
        connection_identity=request.connection_identity,
        limit=request.limit,
    )
    return ReviewOutboxClaimRead(
        items=[
            ReviewOutboxClaimItem(
                id=row.id,
                target_type=row.target_type,
                target_id=row.target_id,
                message_class=row.message_class,
                content=row.content,
                attempt_count=row.attempt_count,
            )
            for row in rows
        ]
    )


@router.post("/channels/qq/review/outbox/{outbox_id}/result", response_model=ReviewOutboxRead)
def review_outbox_result(
    outbox_id: UUID,
    request: ReviewOutboxResultRequest,
    _: None = Depends(dependencies.require_qq_channel_authorization),
    session: Session = Depends(get_session),
) -> ReviewOutboxRead:
    try:
        row = mark_outbox_result(
            session,
            outbox_id=outbox_id,
            connection_identity=request.connection_identity,
            outcome=request.outcome,
            error_code=request.error_code,
            message_id=request.message_id,
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    return ReviewOutboxRead(
        id=row.id,
        target_type=row.target_type,
        target_id=row.target_id,
        message_class=row.message_class,
        status=row.status,
        attempt_count=row.attempt_count,
        error_code=row.error_code,
        external_message_id=row.external_message_id,
        created_at=row.created_at.isoformat(),
    )


def _preference_profile_read(session: Session, scope: R12PreferenceScope) -> PreferenceProfileRead:
    current = session.scalar(
        select(R12PreferenceVersion).where(
            R12PreferenceVersion.scope_id == scope.id,
            R12PreferenceVersion.version == scope.current_version,
        )
    )
    history = list(
        session.scalars(
            select(R12PreferenceVersion)
            .where(R12PreferenceVersion.scope_id == scope.id)
            .order_by(R12PreferenceVersion.version.desc())
            .limit(6)
        )
    )
    return PreferenceProfileRead(
        scope_type=scope.scope_type,
        scope_key=scope.scope_key,
        version=current.version if current else 0,
        state=current.state if current else {"topics": {}},
        history=[
            {
                "version": item.version,
                "status": item.status,
                "restored_from_version": item.restored_from_version,
                "created_at": item.created_at.isoformat(),
            }
            for item in history
        ],
        expires_at=scope.expires_at.isoformat() if scope.expires_at else None,
        created_at=scope.created_at.isoformat(),
    )


@router.get("/admin/r12/preferences/profiles", response_model=list[PreferenceProfileRead])
def list_preference_profiles(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[PreferenceProfileRead]:
    scopes = session.scalars(
        select(R12PreferenceScope)
        .where(R12PreferenceScope.current_version > 0)
        .order_by(R12PreferenceScope.updated_at.desc())
        .limit(200)
    )
    return [_preference_profile_read(session, scope) for scope in scopes]


@router.get("/admin/r12/preferences/feedback", response_model=list[PreferenceFeedbackRead])
def list_preference_feedback(
    limit: int = Query(default=50, ge=1, le=100),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[PreferenceFeedbackRead]:
    rows = session.execute(
        select(R12ReviewFeedback, R12PreferenceAnalysis)
        .join(
            R12PreferenceAnalysis,
            R12PreferenceAnalysis.review_feedback_id == R12ReviewFeedback.id,
        )
        .order_by(R12ReviewFeedback.created_at.desc())
        .limit(limit)
    )
    return [
        PreferenceFeedbackRead(
            review_feedback_id=feedback.id,
            review_event_id=feedback.review_event_id,
            decision_kind=feedback.decision_kind,
            topic_type=analysis.topic_type,
            analysis=analysis.analysis,
            created_at=feedback.created_at.isoformat(),
        )
        for feedback, analysis in rows
    ]


@router.post(
    "/admin/r12/preferences/feedback/{feedback_id}/approve-global",
    response_model=PreferenceProfileRead,
)
def approve_global_preference(
    feedback_id: UUID,
    request: PreferenceGlobalApprovalRequest,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PreferenceProfileRead:
    feedback = session.get(R12ReviewFeedback, feedback_id)
    if feedback is None:
        raise HTTPException(status_code=404, detail="review_feedback_not_found")
    try:
        version = approve_global_signal(
            session,
            feedback=feedback,
            signal_key=request.signal_key,
            signal_value=request.signal_value,
            actor_user_id=actor.id,
        )
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="global_preference_already_approved") from exc
    scope = session.get(R12PreferenceScope, version.scope_id)
    return _preference_profile_read(session, scope)


@router.post(
    "/admin/r12/preferences/{scope_type}/{scope_key}/rollback",
    response_model=PreferenceProfileRead,
)
def rollback_preference(
    scope_type: str,
    scope_key: str,
    request: PreferenceRollbackRequest,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PreferenceProfileRead:
    try:
        version = rollback_preference_scope(
            session,
            scope_type=scope_type,
            scope_key=scope_key,
            target_version=request.target_version,
            actor_user_id=actor.id,
        )
        session.commit()
    except LookupError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    scope = session.get(R12PreferenceScope, version.scope_id)
    return _preference_profile_read(session, scope)


@router.post(
    "/admin/r12/preferences/{scope_type}/{scope_key}/revoke",
    response_model=PreferenceProfileRead,
)
def revoke_preference(
    scope_type: str,
    scope_key: str,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PreferenceProfileRead:
    try:
        version = revoke_preference_scope(
            session,
            scope_type=scope_type,
            scope_key=scope_key,
            actor_user_id=actor.id,
        )
        session.commit()
    except LookupError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    scope = session.get(R12PreferenceScope, version.scope_id)
    return _preference_profile_read(session, scope)


@router.get("/admin/r12/preferences/config", response_model=PreferenceConfigRead)
def get_preference_config(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PreferenceConfigRead:
    row = session.get(R12PreferenceConfig, 1)
    return PreferenceConfigRead(
        ranking_enabled=row.ranking_enabled if row else True,
        prompt_adaptation_enabled=row.prompt_adaptation_enabled if row else True,
        ranker_version=RANKER_VERSION,
    )


@router.put("/admin/r12/preferences/config", response_model=PreferenceConfigRead)
def set_preference_config(
    request: PreferenceConfigWrite,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PreferenceConfigRead:
    row = ensure_config(session)
    row.ranking_enabled = request.ranking_enabled
    row.prompt_adaptation_enabled = request.prompt_adaptation_enabled
    row.ranker_version = RANKER_VERSION
    row.updated_by_user_id = actor.id
    session.commit()
    return PreferenceConfigRead(
        ranking_enabled=row.ranking_enabled,
        prompt_adaptation_enabled=row.prompt_adaptation_enabled,
        ranker_version=row.ranker_version,
    )


@router.get("/admin/r12/training/samples", response_model=list[TrainingSampleRead])
def list_training_samples(
    status: str | None = Query(default=None, max_length=16),
    sample_type: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=100, ge=1, le=200),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[TrainingSampleRead]:
    query = select(R12TrainingSample).order_by(R12TrainingSample.created_at.desc()).limit(limit)
    if status:
        query = query.where(R12TrainingSample.status == status)
    if sample_type:
        query = query.where(R12TrainingSample.sample_type == sample_type)
    return [TrainingSampleRead(**training_sample_read(row)) for row in session.scalars(query)]


@router.post(
    "/admin/r12/training/samples/{sample_id}/decision",
    response_model=TrainingSampleRead,
)
def decide_training_sample(
    sample_id: UUID,
    request: TrainingSampleDecisionWrite,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> TrainingSampleRead:
    try:
        sample = approve_training_sample(
            session,
            sample_id=sample_id,
            approved=request.approved,
            actor=actor,
        )
        session.commit()
    except LookupError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return TrainingSampleRead(**training_sample_read(sample))


def _training_dataset_read(dataset: R12TrainingDataset) -> TrainingDatasetRead:
    return TrainingDatasetRead(
        id=dataset.id,
        dataset_kind=dataset.dataset_kind,
        version=dataset.version,
        status=dataset.status,
        sample_count=dataset.sample_count,
        sha256=dataset.sha256,
        local_model_dataset_id=dataset.local_model_dataset_id,
        created_at=dataset.created_at.isoformat(),
    )


@router.get("/admin/r12/training/datasets", response_model=list[TrainingDatasetRead])
def list_training_datasets(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[TrainingDatasetRead]:
    rows = session.scalars(select(R12TrainingDataset).order_by(R12TrainingDataset.created_at.desc()))
    return [_training_dataset_read(row) for row in rows]


@router.post("/admin/r12/training/datasets/freeze", response_model=TrainingDatasetRead, status_code=201)
def freeze_dataset(
    request: TrainingDatasetFreezeRequest,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> TrainingDatasetRead:
    try:
        dataset = freeze_training_dataset(
            session,
            dataset_kind=request.dataset_kind,
            version=request.version,
            actor=actor,
        )
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="dataset_version_already_exists") from exc
    return _training_dataset_read(dataset)


@router.get(
    "/admin/r12/training/datasets/{dataset_id}/export",
    response_model=TrainingDatasetExportRead,
)
def export_dataset(
    dataset_id: UUID,
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> TrainingDatasetExportRead:
    dataset = session.get(R12TrainingDataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="training_dataset_not_found")
    try:
        return TrainingDatasetExportRead(**export_training_dataset(dataset))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/admin/r12/preferences/evaluations",
    response_model=PreferenceEvaluationRunRead,
    status_code=201,
)
def create_preference_evaluation(
    request: PreferenceEvaluationRunRequest,
    actor: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> PreferenceEvaluationRunRead:
    result = run_fixed_evaluation(request.seed)
    row = R12PreferenceEvalRun(
        dataset_version=result["dataset_version"],
        seed=request.seed,
        metrics=result["metrics"],
        cases=result["cases"],
        created_by_user_id=actor.id,
    )
    session.add(row)
    session.commit()
    return PreferenceEvaluationRunRead(
        id=row.id,
        dataset_version=row.dataset_version,
        seed=row.seed,
        metrics=row.metrics,
        cases=row.cases,
        created_at=row.created_at.isoformat(),
    )


@router.get("/admin/r12/preferences/evaluations", response_model=list[PreferenceEvaluationRunRead])
def list_preference_evaluations(
    limit: int = Query(default=10, ge=1, le=50),
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> list[PreferenceEvaluationRunRead]:
    rows = session.scalars(
        select(R12PreferenceEvalRun)
        .order_by(R12PreferenceEvalRun.created_at.desc())
        .limit(limit)
    )
    return [
        PreferenceEvaluationRunRead(
            id=row.id,
            dataset_version=row.dataset_version,
            seed=row.seed,
            metrics=row.metrics,
            cases=row.cases,
            created_at=row.created_at.isoformat(),
        )
        for row in rows
    ]


@router.get("/admin/r12/preferences/metrics")
def read_preference_metrics(
    _: User = Depends(dependencies.require_current_admin_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    total = int(session.scalar(select(func.count()).select_from(R12ReviewFeedback)) or 0)
    candidate_choices = int(
        session.scalar(
            select(func.count()).select_from(R12ReviewFeedback).where(
                R12ReviewFeedback.decision_kind == "candidate"
            )
        ) or 0
    )
    top_one = int(
        session.scalar(
            select(func.count()).select_from(R12ReviewFeedback).where(
                R12ReviewFeedback.decision_kind == "candidate",
                R12ReviewFeedback.selected_candidate_order == 1,
            )
        ) or 0
    )
    free_text = int(
        session.scalar(
            select(func.count()).select_from(R12ReviewFeedback).where(
                R12ReviewFeedback.decision_kind.in_(("free_text", "edited"))
            )
        ) or 0
    )
    proactive_total = int(
        session.scalar(
            select(func.count()).select_from(R12ReviewFeedback).where(
                R12ReviewFeedback.proactive_approved.is_not(None)
            )
        ) or 0
    )
    proactive_approved = int(
        session.scalar(
            select(func.count()).select_from(R12ReviewFeedback).where(
                R12ReviewFeedback.proactive_approved.is_(True)
            )
        ) or 0
    )
    candidates_total = int(session.scalar(select(func.count()).select_from(R12ReviewCandidate)) or 0)
    duplicate_total = int(
        session.scalar(
            select(func.count()).select_from(R12ReviewCandidate).where(
                R12ReviewCandidate.invalid_reason == "duplicate_or_near_duplicate"
            )
        ) or 0
    )
    latencies = session.execute(
        select(R12ReviewFeedback.created_at, R12PreferenceEvidence.created_at)
        .join(
            R12PreferenceEvidence,
            R12PreferenceEvidence.review_feedback_id == R12ReviewFeedback.id,
        )
        .limit(1000)
    ).all()
    latency_values = []
    for feedback_at, evidence_at in latencies:
        if feedback_at is not None and evidence_at is not None:
            latency_values.append(abs((evidence_at - feedback_at).total_seconds() * 1000))
    return {
        "data_source": "recorded_review_feedback",
        "feedback_count": total,
        "top1_selection_rate": top_one / candidate_choices if candidate_choices else None,
        "top4_acceptance_rate": candidate_choices / total if total else None,
        "free_input_rate": free_text / total if total else None,
        "proactive_approval_rate": proactive_approved / proactive_total if proactive_total else None,
        "candidate_duplicate_rate": duplicate_total / candidates_total if candidates_total else None,
        "persona_consistency": None,
        "factual_accuracy": None,
        "preference_update_latency_ms": (
            sum(latency_values) / len(latency_values) if latency_values else None
        ),
        "quality_note": "Persona consistency and factual accuracy require blinded human annotations.",
    }
