"""Staging-only service identity; never treats a service as an end user."""

import re
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.auth import hash_auth_token
from packages.chat.request_reservations import AuthenticatedPrincipal
from packages.persistence.models import AuthSession, R12C13ServiceCredential, WorkerNode

router = APIRouter()


def require_r12c13_service(
    authorization: str | None = Header(default=None),
    session: Session = Depends(dependencies.get_session),
) -> AuthenticatedPrincipal:
    if dependencies.settings.app_env != "test":
        raise HTTPException(status_code=404, detail="Not found")
    scheme, separator, token = (authorization or "").partition(" ")
    if scheme != "Bearer" or separator != " " or not re.fullmatch(r"[A-Za-z0-9._~-]{32,512}", token):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    service_token = dependencies.settings.service_token
    if service_token is not None and secrets.compare_digest(
        token.encode("ascii"), service_token.get_secret_value().encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    digest = hash_auth_token(token)
    credential = session.scalar(select(R12C13ServiceCredential).where(R12C13ServiceCredential.token_hash == digest))
    if (
        credential is None
        or credential.revoked_at is not None
        or credential.scope != "r12c13.synthetic"
        or session.scalar(select(WorkerNode.id).where(WorkerNode.worker_token_hash == digest)) is not None
        or session.scalar(select(AuthSession.id).where(AuthSession.token_hash == digest)) is not None
    ):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    expires_at = credential.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    return AuthenticatedPrincipal(kind="service", identifier=str(credential.principal_id))


@router.get("/r12c13/identity")
def identity(principal: AuthenticatedPrincipal = Depends(require_r12c13_service)) -> dict[str, str]:
    return {"principal_kind": principal.kind, "principal_id": principal.identifier}
