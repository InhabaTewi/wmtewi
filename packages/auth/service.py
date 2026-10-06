import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from packages.persistence.models import AuthSession, User


def hash_auth_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_client_value(value: str | None) -> str | None:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value else None


def create_auth_session(
    session: Session,
    user: User,
    *,
    ttl_seconds: int,
    user_agent: str | None = None,
    client_ip: str | None = None,
) -> tuple[AuthSession, str]:
    token = secrets.token_urlsafe(32)
    record = AuthSession(
        user_id=user.id,
        token_hash=hash_auth_token(token),
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
        user_agent=user_agent,
        ip_hash=hash_client_value(client_ip),
    )
    session.add(record)
    session.flush()
    return record, token