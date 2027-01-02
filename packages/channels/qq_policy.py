from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.persistence.config import settings
from packages.persistence.models import AdminOperationAuditEvent, QQGroupPolicy, QQRuntimePolicy, User
from packages.schemas.qq_management import (
    QQGroupPolicyRead, QQGroupPolicyWrite, QQRuntimePolicyPatch, QQRuntimePolicyRead,
)


CONFIRM_PHRASE = "UPDATE QQ SAFETY POLICY"


class QQPolicyError(ValueError):
    pass


def get_qq_runtime_policy(session: Session) -> QQRuntimePolicy:
    policy = session.get(QQRuntimePolicy, 1)
    if policy is None:
        policy = QQRuntimePolicy(id=1)
        session.add(policy)
        session.flush()
    return policy


def read_qq_runtime_policy(policy: QQRuntimePolicy) -> QQRuntimePolicyRead:
    effective_mode = policy.chat_mode if policy.chat_mode == settings.qq_chat_mode else "LOCAL_ONLY"
    return QQRuntimePolicyRead(
        chat_mode=policy.chat_mode,
        effective_chat_mode=effective_mode,
        group_chat_enabled=policy.group_chat_enabled,
        effective_group_chat_enabled=policy.group_chat_enabled and settings.qq_group_enabled,
        external_analysis_enabled=policy.external_analysis_enabled,
        effective_external_analysis_enabled=(
            policy.external_analysis_enabled
            and settings.qq_allow_external_analysis
            and effective_mode == "HYBRID_AGENT"
        ),
        outbound_enabled=policy.outbound_enabled,
        effective_outbound_enabled=(
            policy.outbound_enabled and settings.qq_outbound_enabled and not policy.emergency_stop
        ),
        emergency_stop=policy.emergency_stop,
        daily_reply_limit=policy.daily_reply_limit,
        per_minute_reply_limit=policy.per_minute_reply_limit,
        **effective_batch_settings(policy),
        inference_enabled=not policy.emergency_stop,
        updated_at=policy.updated_at or datetime.now(UTC),
    )


def effective_batch_settings(policy: QQRuntimePolicy) -> dict[str, int]:
    window = policy.batch_window_ms if policy.batch_window_ms is not None else settings.qq_batch_window_ms
    max_wait = policy.batch_max_wait_ms if policy.batch_max_wait_ms is not None else settings.qq_batch_max_wait_ms
    max_items = policy.batch_max_items if policy.batch_max_items is not None else settings.qq_batch_max_items
    return {"batch_window_ms": window, "batch_max_wait_ms": max(max_wait, window), "batch_max_items": max_items}


def update_qq_runtime_policy(
    session: Session,
    actor: User,
    request: QQRuntimePolicyPatch,
) -> QQRuntimePolicy:
    if request.confirm_phrase != CONFIRM_PHRASE:
        session.add(AdminOperationAuditEvent(
            actor_user_id=actor.id,
            action="qq_policy.update",
            target="qq_runtime_policy",
            result="rejected",
            request_id=request.request_id,
            confirmation_matched=False,
            redacted_summary="QQ safety policy confirmation rejected",
        ))
        session.commit()
        raise QQPolicyError("confirmation_rejected")
    policy = get_qq_runtime_policy(session)
    for field in (
        "chat_mode", "group_chat_enabled", "external_analysis_enabled", "outbound_enabled",
        "emergency_stop", "daily_reply_limit", "per_minute_reply_limit",
        "batch_window_ms", "batch_max_wait_ms", "batch_max_items",
    ):
        value = getattr(request, field)
        if value is not None:
            setattr(policy, field, value)
    batch = effective_batch_settings(policy)
    if batch["batch_window_ms"] and (policy.batch_max_wait_ms or settings.qq_batch_max_wait_ms) < batch["batch_window_ms"]:
        session.rollback()
        raise QQPolicyError("batch_max_wait_below_window")
    policy.updated_by_user_id = actor.id
    session.add(AdminOperationAuditEvent(
        actor_user_id=actor.id,
        action="qq_policy.update",
        target="qq_runtime_policy",
        result="success",
        request_id=request.request_id,
        confirmation_matched=True,
        redacted_summary="QQ safety policy updated",
        metadata_={
            "effective_outbound_enabled": bool(
                policy.outbound_enabled and settings.qq_outbound_enabled and not policy.emergency_stop
            ),
            "effective_group_chat_enabled": bool(policy.group_chat_enabled and settings.qq_group_enabled),
            "emergency_stop": bool(policy.emergency_stop),
            **batch,
            "updated_at": datetime.now(UTC).isoformat(),
        },
    ))
    session.commit()
    return policy


def _mask(value: str) -> str:
    return f"{value[:3]}***{value[-2:]}" if len(value) > 5 else "***"


def default_group_reply_mode() -> str:
    return "mention" if settings.qq_group_require_mention else "all"


def read_qq_group_policy(group_id: str, row: QQGroupPolicy | None) -> QQGroupPolicyRead:
    return QQGroupPolicyRead(
        group_id=group_id,
        group_id_masked=_mask(group_id),
        allowlisted_by_deployment=group_id in settings.qq_group_allowlist,
        configured=row is not None,
        enabled=row.enabled if row is not None else True,
        reply_mode=row.reply_mode if row is not None else default_group_reply_mode(),
        nickname_keywords=list(row.nickname_keywords) if row is not None else [],
        cooldown_seconds=row.cooldown_seconds if row is not None else 0,
        per_minute_limit=row.per_minute_limit if row is not None else 10,
        user_allowlist_masked=[_mask(item) for item in (row.user_allowlist if row is not None else [])],
        user_blocklist_masked=[_mask(item) for item in (row.user_blocklist if row is not None else [])],
        admin_bypass_cooldown=row.admin_bypass_cooldown if row is not None else True,
        updated_at=row.updated_at if row is not None else None,
    )


def list_qq_group_policies(session: Session) -> list[QQGroupPolicyRead]:
    rows = {row.group_id: row for row in session.scalars(select(QQGroupPolicy))}
    group_ids = sorted(set(settings.qq_group_allowlist) | set(rows))
    return [read_qq_group_policy(group_id, rows.get(group_id)) for group_id in group_ids]


def put_qq_group_policy(session: Session, actor: User, group_id: str, request: QQGroupPolicyWrite) -> QQGroupPolicy:
    if request.confirm_phrase != CONFIRM_PHRASE:
        session.add(AdminOperationAuditEvent(
            actor_user_id=actor.id, action="qq_group_policy.update", target="qq_group_policy",
            result="rejected", request_id=request.request_id, confirmation_matched=False,
            redacted_summary="QQ group policy confirmation rejected",
        ))
        session.commit()
        raise QQPolicyError("confirmation_rejected")
    if not group_id.isdecimal() or len(group_id) > 20:
        raise QQPolicyError("invalid_group_id")
    if group_id not in settings.qq_group_allowlist:
        raise QQPolicyError("group_not_allowlisted_by_deployment")
    row = session.get(QQGroupPolicy, group_id) or QQGroupPolicy(group_id=group_id)
    for field in (
        "enabled", "reply_mode", "nickname_keywords", "cooldown_seconds", "per_minute_limit",
        "user_allowlist", "user_blocklist", "admin_bypass_cooldown",
    ):
        setattr(row, field, getattr(request, field))
    row.updated_by_user_id = actor.id
    session.add(row)
    session.add(AdminOperationAuditEvent(
        actor_user_id=actor.id, action="qq_group_policy.update", target="qq_group_policy",
        result="success", request_id=request.request_id, confirmation_matched=True,
        redacted_summary="QQ group policy updated",
        metadata_={
            "group_id_masked": _mask(group_id), "reply_mode": request.reply_mode, "enabled": request.enabled,
            "cooldown_seconds": request.cooldown_seconds, "allowlist_count": len(request.user_allowlist),
            "blocklist_count": len(request.user_blocklist),
        },
    ))
    session.commit()
    return row
