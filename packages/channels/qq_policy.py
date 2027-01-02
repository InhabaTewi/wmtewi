from datetime import UTC, datetime

from sqlalchemy.orm import Session

from packages.persistence.config import settings
from packages.persistence.models import AdminOperationAuditEvent, QQRuntimePolicy, User
from packages.schemas.qq_management import QQRuntimePolicyPatch, QQRuntimePolicyRead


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
        updated_at=policy.updated_at or datetime.now(UTC),
    )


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
    ):
        value = getattr(request, field)
        if value is not None:
            setattr(policy, field, value)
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
            "updated_at": datetime.now(UTC).isoformat(),
        },
    ))
    session.commit()
    return policy
