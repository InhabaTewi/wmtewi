import asyncio
import os
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.persistence.config import settings
from packages.persistence.models import (
    ExternalDataGrant, ExternalModelCall, ManagedModel, ManagedProvider, ModelRoutingPreference, SessionRecord, User,
)
from packages.providers.base import ProviderError
from packages.providers.managed_endpoint import ManagedOpenAIProvider, approved_endpoint
from packages.providers.model_ledger import ModelRoutingError, available_target, granted_scopes, lock_writes
from packages.providers.model_policy import target_digest
from packages.schemas.model_routing import ConsentInput, ModelInput, ModelKey, ProviderInput, RoutingOptions


router = APIRouter()
Current = Annotated[User, Depends(dependencies.require_current_user)]
Admin = Annotated[User, Depends(dependencies.require_current_admin_user)]
Database = Annotated[Session, Depends(dependencies.get_session)]


def _enabled() -> None:
    if not settings.web_managed_models_enabled:
        raise HTTPException(404, "未启用模型管理")


def _catalog_write(session: Session) -> None:
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(130801)"))
    else:
        lock_writes(session)


def _owned(session: Session, owner: User, sid: str) -> None:
    if session.scalar(select(SessionRecord.id).where(
        SessionRecord.id == sid, SessionRecord.owner_user_id == owner.id, SessionRecord.channel == "web",
    )) is None:
        raise HTTPException(404, "未找到会话")


def _call(row: ExternalModelCall, *, admin: bool = False) -> dict[str, object]:
    expired = row.status == "reserved" and row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC)
    return {
        "trace_id": row.trace_id, "session_id": row.session_id, "model": row.model_id, "provider": row.provider_id,
        "mode": row.mode, "scopes": row.scopes, "started_at": row.started_at,
        "status": "unknown" if expired else row.status, "error": row.error if admin else None,
        "elapsed_ms": row.elapsed_ms, "input_tokens": row.input_tokens, "output_tokens": row.output_tokens,
        "total_tokens": row.total_tokens, "cached_tokens": row.cached_tokens, "metering": row.metering,
        "cost_micros": row.cost_micros, "reserved_micros": row.reserved_micros,
        "currency": row.currency, "price_version": row.price_version, **({"owner_id": row.owner_id} if admin else {}),
    }


@router.get("/user/model-routing")
def catalog(user: Current, session: Database) -> dict:
    if not settings.web_managed_models_enabled:
        return {"enabled": False, "models": []}
    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    calls = ExternalModelCall
    total = session.scalar(select(func.count()).select_from(calls).where(
        calls.owner_id == user.id, calls.started_at >= day,
    )) or 0
    models = []
    for row, provider_row in session.execute(select(ManagedModel, ManagedProvider).join(ManagedProvider)):
        config = ModelInput.model_validate(row.config)
        provider = ProviderInput.model_validate(provider_row.config)
        if not (config.enabled and provider.enabled and config.modes and config.permits_user(user.id)):
            continue
        count = session.scalar(select(func.count()).select_from(calls).where(
            calls.owner_id == user.id, calls.model_id == row.id, calls.started_at >= day,
        )) or 0
        configured = True
        try:
            ManagedOpenAIProvider(provider, config)
        except ProviderError:
            configured = False
        models.append({
            "id": row.id, "alias": config.alias, "provider": provider.name, "modes": sorted(config.modes),
            "default_for": sorted(config.default_for), "scopes": sorted(config.allowed_scopes),
            "available": configured, "health": ("unknown" if not provider_row.last_success_at
                                                else "degraded" if provider_row.last_error else "healthy"),
            "remaining_calls": max(0, min(config.user_daily_calls - count,
                                          settings.external_model_user_daily_calls - total)),
            "price": config.price, "target_revision": target_digest(provider, config),
        })
    return {"enabled": True, "models": models}


@router.get("/user/model-routing/usage")
def user_usage(user: Current, session: Database) -> list[dict[str, object]]:
    _enabled()
    return [_call(row) for row in session.scalars(select(ExternalModelCall).where(
        ExternalModelCall.owner_id == user.id,
    ).order_by(ExternalModelCall.started_at.desc()).limit(50))]


@router.get("/user/model-routing/sessions/{sid}", response_model=RoutingOptions)
def preferences(sid: str, user: Current, session: Database) -> RoutingOptions:
    _enabled()
    _owned(session, user, sid)
    row = session.get(ModelRoutingPreference, sid)
    return RoutingOptions.model_validate(row.options) if row is not None and row.owner_id == user.id else RoutingOptions()


@router.put("/user/model-routing/sessions/{sid}", response_model=RoutingOptions)
def set_preferences(sid: str, body: RoutingOptions, user: Current, session: Database) -> RoutingOptions:
    _enabled()
    _owned(session, user, sid)
    session.merge(ModelRoutingPreference(session_id=sid, owner_id=user.id, options=body.model_dump(mode="json")))
    session.commit()
    return body


@router.post("/user/model-routing/consent/preview")
def consent_preview(body: ConsentInput, user: Current, session: Database, sid: str | None = None) -> dict:
    _enabled()
    if sid:
        _owned(session, user, sid)
    try:
        target = available_target(session, body.model, body.mode, owner=user.id)
    except ModelRoutingError as exc:
        raise HTTPException(exc.http_status or 503, str(exc)) from exc
    return {"scopes": sorted(granted_scopes(session, target, user.id, sid or "", body.mode, None))}


@router.put("/user/model-routing/consent")
def set_consent(body: ConsentInput, user: Current, session: Database, sid: str | None = None) -> dict:
    _enabled()
    if sid:
        _owned(session, user, sid)
    if not body.scopes:
        row = session.get(ExternalDataGrant, (user.id, sid or "", body.model, body.mode))
        if row is not None:
            row.scopes = []
        elif sid:
            model = session.get(ManagedModel, body.model)
            if model is not None:
                session.add(ExternalDataGrant(owner_id=user.id, context_key=sid, model_id=body.model, mode=body.mode,
                                              scopes=[], target_digest="revoked"))
        session.commit()
        return {"scopes": []}
    try:
        target = available_target(session, body.model, body.mode, owner=user.id)
    except ModelRoutingError as exc:
        raise HTTPException(exc.http_status or 503, str(exc)) from exc
    if "question" not in body.scopes or not body.scopes.issubset(target.model.allowed_scopes):
        raise HTTPException(422, "授权必须包含当前问题，且不能超过所选模型的许可范围")
    if body.target_revision != target.digest:
        raise HTTPException(409, "外部接收方已变更，请重新确认授权")
    if body.mode == "HYBRID_AGENT" and "persona" in body.scopes:
        raise HTTPException(422, "外部辅助不使用角色设定")
    session.merge(ExternalDataGrant(owner_id=user.id, context_key=sid or "", model_id=body.model,
                                    mode=body.mode, scopes=sorted(body.scopes), target_digest=target.digest))
    session.commit()
    return {"scopes": sorted(body.scopes)}


@router.get("/admin/model-routing")
def admin_catalog(_: Admin, session: Database) -> dict:
    _enabled()
    providers = []
    for row in session.scalars(select(ManagedProvider).order_by(ManagedProvider.id)):
        config = ProviderInput.model_validate(row.config)
        providers.append({
            "id": row.id, "config": row.config,
            "key_configured": bool(os.environ.get(f"WMTEWI_EXTERNAL_KEY_{config.secret_ref}")),
            "last_success_at": row.last_success_at, "last_error": row.last_error,
        })
    return {
        "providers": providers,
        "models": [dict(id=row.id, config=row.config) for row in session.scalars(
            select(ManagedModel).order_by(ManagedModel.id)
        )],
        "budgets": {
            "user_daily_cost_micros": settings.external_model_user_daily_budget_micros,
            "provider_daily_cost_micros": settings.external_model_provider_daily_budget_micros,
            "system_daily_cost_micros": settings.external_model_system_daily_budget_micros,
        },
        "usage": [_call(row, admin=True) for row in session.scalars(select(ExternalModelCall).order_by(
            ExternalModelCall.started_at.desc(),
        ).limit(100))],
    }


@router.put("/admin/model-routing/providers/{provider_id}")
def put_provider(provider_id: ModelKey, body: ProviderInput, _: Admin, session: Database) -> dict:
    _enabled()
    try:
        endpoint = approved_endpoint(body)
    except ProviderError as exc:
        raise HTTPException(422, str(exc)) from exc
    _catalog_write(session)
    config = body.model_copy(update={"endpoint": endpoint}).model_dump(mode="json")
    row = session.get(ManagedProvider, provider_id)
    if row is None:
        session.add(ManagedProvider(id=provider_id, config=config))
    else:
        if row.config != config:
            row.last_success_at = None
            row.last_error = None
        row.config = config
    session.commit()
    return {"id": provider_id}


@router.put("/admin/model-routing/models/{model_id}")
def put_model(model_id: ModelKey, body: ModelInput, _: Admin, session: Database) -> dict:
    _enabled()
    if not body.default_for.issubset(body.modes) or (body.default_for and not body.enabled):
        raise HTTPException(422, "默认模型必须启用并允许对应模式")
    if body.allowed_user_ids is not None and body.default_for:
        raise HTTPException(422, "限定用户的模型不能设为全局默认")
    if "question" not in body.allowed_scopes:
        raise HTTPException(422, "模型必须允许单独授权当前问题")
    if body.price is None and any(limit is not None for limit in (
        body.daily_cost_micros, body.user_daily_cost_micros, body.request_cost_micros,
    )):
        raise HTTPException(422, "设置费用限制前必须保存价格")
    _catalog_write(session)
    if session.get(ManagedProvider, body.provider) is None:
        raise HTTPException(404, "未找到供应商")
    if body.default_for:
        for other in session.scalars(select(ManagedModel).where(ManagedModel.id != model_id)):
            config = ModelInput.model_validate(other.config)
            if config.default_for.intersection(body.default_for):
                other.config = config.model_copy(update={
                    "default_for": config.default_for - body.default_for,
                }).model_dump(mode="json")
    session.merge(ManagedModel(id=model_id, provider_id=body.provider, config=body.model_dump(mode="json")))
    session.commit()
    return {"id": model_id}


@router.post("/admin/model-routing/models/{model_id}/test")
async def test_endpoint(model_id: ModelKey, _: Admin, session: Database) -> dict:
    _enabled()
    row = session.get(ManagedModel, model_id)
    if row is None:
        raise HTTPException(404, "未找到模型")
    model = ModelInput.model_validate(row.config)
    provider_row = session.get(ManagedProvider, model.provider)
    if provider_row is None:
        raise HTTPException(404, "未找到供应商")
    adapter = None
    detail = "endpoint unavailable"
    try:
        adapter = ManagedOpenAIProvider(ProviderInput.model_validate(provider_row.config), model, probe=True)
        async with asyncio.timeout(20):
            health = await adapter.health_status()
        state = health.state
        detail = health.detail
    except (ProviderError, TimeoutError):
        state = "unavailable"
    finally:
        if adapter is not None:
            await adapter.aclose()
    provider_row.last_error = None if state == "healthy" else state
    if state == "healthy":
        provider_row.last_success_at = datetime.now(UTC)
    session.commit()
    return {"state": state, "detail": detail}
