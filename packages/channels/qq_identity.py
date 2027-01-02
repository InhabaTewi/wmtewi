from datetime import UTC, datetime, timedelta
from hashlib import sha256
import secrets
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.persistence.models import (
    AdminOperationAuditEvent, QQBindingAttempt, QQBindingChallenge, QQIdentityBinding, User,
)


CHALLENGE_TTL = timedelta(minutes=10)
CHALLENGE_CREATION_LIMIT = 3
BIND_ATTEMPT_WINDOW = timedelta(minutes=10)
BIND_ATTEMPT_LIMIT = 5


class QQBindingError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def create_qq_binding_challenge(session: Session, actor: User) -> tuple[QQBindingChallenge, str]:
    now = datetime.now(UTC)
    recent = session.scalar(
        select(func.count()).select_from(QQBindingChallenge).where(
            QQBindingChallenge.user_id == actor.id,
            QQBindingChallenge.created_at >= now - timedelta(hours=1),
        )
    ) or 0
    if recent >= CHALLENGE_CREATION_LIMIT:
        raise QQBindingError("rate_limited")

    code = secrets.token_urlsafe(24)
    challenge = QQBindingChallenge(
        user_id=actor.id,
        code_hash=sha256(code.encode("utf-8")).hexdigest(),
        expires_at=now + CHALLENGE_TTL,
    )
    session.add(challenge)
    session.flush()
    session.add(_audit(actor, "qq_binding.challenge", "created", str(challenge.id)))
    session.commit()
    return challenge, code


def accept_qq_binding_code(
    session: Session, qq_subject: str, code: str, *, raw_event_id: str,
) -> bool:
    previous_attempt = session.scalar(
        select(QQBindingAttempt).where(QQBindingAttempt.raw_event_id == raw_event_id)
    )
    if previous_attempt is not None:
        return previous_attempt.succeeded
    now = datetime.now(UTC)
    attempts = session.scalar(
        select(func.count()).select_from(QQBindingAttempt).where(
            QQBindingAttempt.channel_user_key == qq_subject,
            QQBindingAttempt.created_at >= now - BIND_ATTEMPT_WINDOW,
        )
    ) or 0
    if attempts >= BIND_ATTEMPT_LIMIT:
        return False

    challenge = session.scalar(
        select(QQBindingChallenge).where(
            QQBindingChallenge.code_hash == sha256(code.encode("utf-8")).hexdigest(),
            QQBindingChallenge.expires_at > now,
            QQBindingChallenge.qq_proof_at.is_(None),
            QQBindingChallenge.consumed_at.is_(None),
        )
    )
    session.add(QQBindingAttempt(
        channel_user_key=qq_subject,
        raw_event_id=raw_event_id,
        succeeded=challenge is not None,
    ))
    if challenge is not None:
        challenge.qq_subject = qq_subject
        challenge.qq_proof_at = now
    session.commit()
    return challenge is not None


def confirm_qq_binding(
    session: Session, actor: User, challenge_id: UUID, request_id: str,
) -> QQIdentityBinding:
    now = datetime.now(UTC)
    challenge = session.scalar(
        select(QQBindingChallenge).where(
            QQBindingChallenge.id == challenge_id,
            QQBindingChallenge.user_id == actor.id,
            QQBindingChallenge.expires_at > now,
            QQBindingChallenge.qq_proof_at.is_not(None),
            QQBindingChallenge.consumed_at.is_(None),
        )
    )
    if challenge is None or challenge.qq_subject is None:
        raise QQBindingError("challenge_not_ready")

    subject_binding = session.get(QQIdentityBinding, challenge.qq_subject)
    if subject_binding is not None and subject_binding.user_id != actor.id:
        raise QQBindingError("identity_already_bound")
    another_binding = session.scalar(
        select(QQIdentityBinding).where(
            QQIdentityBinding.user_id == actor.id,
        )
    )
    if another_binding is not None and another_binding.provider_subject != challenge.qq_subject:
        raise QQBindingError("account_already_bound")

    if subject_binding is None:
        subject_binding = QQIdentityBinding(
            provider_subject=challenge.qq_subject,
            user_id=actor.id,
            bound_at=now,
        )
        session.add(subject_binding)
    else:
        subject_binding.revoked_at = None
        subject_binding.bound_at = now
    challenge.consumed_at = now
    session.add(_audit(actor, "qq_binding.confirm", "success", request_id, challenge.qq_subject))
    session.commit()
    return subject_binding


def revoke_qq_binding(session: Session, actor: User, request_id: str) -> bool:
    binding = session.scalar(
        select(QQIdentityBinding).where(
            QQIdentityBinding.user_id == actor.id,
            QQIdentityBinding.revoked_at.is_(None),
        )
    )
    if binding is None:
        return False
    binding.revoked_at = datetime.now(UTC)
    session.add(_audit(actor, "qq_binding.revoke", "success", request_id, binding.provider_subject))
    session.commit()
    return True


def binding_challenge_status(
    session: Session, actor: User, challenge_id: UUID,
) -> tuple[QQBindingChallenge, str]:
    challenge = session.scalar(
        select(QQBindingChallenge).where(
            QQBindingChallenge.id == challenge_id,
            QQBindingChallenge.user_id == actor.id,
        )
    )
    if challenge is None:
        raise QQBindingError("challenge_not_found")
    now = datetime.now(UTC)
    if challenge.consumed_at is not None:
        state = "completed"
    elif (
        challenge.expires_at.replace(tzinfo=UTC)
        if challenge.expires_at.tzinfo is None else challenge.expires_at
    ) <= now:
        state = "expired"
    elif challenge.qq_proof_at is not None:
        state = "waiting_for_web_confirmation"
    else:
        state = "waiting_for_qq"
    return challenge, state


def current_qq_binding(session: Session, actor: User) -> QQIdentityBinding | None:
    return session.scalar(
        select(QQIdentityBinding).where(
            QQIdentityBinding.user_id == actor.id,
            QQIdentityBinding.revoked_at.is_(None),
        )
    )


def mask_qq_subject(subject: str | None) -> str | None:
    if subject is None:
        return None
    return f"***{subject[-4:]}" if len(subject) > 4 else "***"


def _audit(
    actor: User, action: str, result: str, request_id: str,
    qq_subject: str | None = None,
) -> AdminOperationAuditEvent:
    digest = sha256(qq_subject.encode("utf-8")).hexdigest()[:16] if qq_subject else None
    return AdminOperationAuditEvent(
        actor_user_id=actor.id,
        action=action,
        target="qq_identity",
        result=result,
        request_id=request_id,
        confirmation_matched=True,
        redacted_summary="QQ identity binding state changed",
        metadata_={"qq_subject_digest": digest, "recorded_at": datetime.now(UTC).isoformat()},
    )
