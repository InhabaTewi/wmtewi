from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable
from uuid import UUID

from sqlalchemy import and_, func, select, text
from sqlalchemy.orm import Session

from packages.persistence.config import settings
from packages.persistence.models import (
    ExternalDataGrant, ExternalModelCall, GenerationCancellation, ManagedModel, ManagedProvider, SessionRecord, User,
)
from packages.providers.base import ProviderError
from packages.providers.model_policy import target_digest
from packages.schemas.model_routing import DataScope, ExternalMode, ModelInput, Price, ProviderInput


class ModelRoutingError(ProviderError):
    def __init__(self, code: str, message: str, status: int = 503):
        super().__init__(message, http_status=status, diagnostic_code=code)


Factory = Callable[[], Session]


@dataclass(frozen=True)
class ExternalTarget:
    model_id: str
    provider: ProviderInput
    model: ModelInput

    @property
    def digest(self) -> str:
        return target_digest(self.provider, self.model)


def available_target(session: Session, model_id: str | None, mode: ExternalMode,
                     *, owner: UUID | None = None) -> ExternalTarget:
    choices = session.execute(select(ManagedModel, ManagedProvider).join(ManagedProvider).where(
        ManagedModel.id == model_id,
    ) if model_id else select(ManagedModel, ManagedProvider).join(ManagedProvider)).all()
    for row, provider_row in choices:
        model = ModelInput.model_validate(row.config)
        provider = ProviderInput.model_validate(provider_row.config)
        if (model.enabled and provider.enabled and model.permits_user(owner) and mode in model.modes
                and (model_id or mode in model.default_for)):
            return ExternalTarget(row.id, provider, model)
    raise ModelRoutingError("model_unavailable", "所选外部模型不可用")


def granted_scopes(session: Session, target: ExternalTarget, owner: UUID, session_id: str,
                   mode: ExternalMode, once: set[DataScope] | None) -> set[DataScope]:
    if once is None:
        row = session.get(ExternalDataGrant, (owner, session_id, target.model_id, mode))
        if row is None:
            row = session.get(ExternalDataGrant, (owner, "", target.model_id, mode))
        requested = set(row.scopes) if row is not None and row.target_digest == target.digest else set()
    else:
        requested = once
    return target.model.allowed_scopes.intersection(requested)


def cost(price: Price, input_tokens: int, output_tokens: int, cached: int = 0) -> int:
    cached = min(cached, input_tokens)
    cache_rate = (price.input_micros_per_million if price.cached_micros_per_million is None
                  else price.cached_micros_per_million)
    amount = ((input_tokens - cached) * price.input_micros_per_million + cached * cache_rate
              + output_tokens * price.output_micros_per_million)
    return (amount + 999_999) // 1_000_000


def lock_writes(session: Session) -> None:
    if session.get_bind().dialect.name == "sqlite":
        session.execute(text("BEGIN IMMEDIATE"))


def lock_chat_session(session: Session, sid: str, owner: UUID) -> None:
    lock_writes(session)
    if session.scalar(select(SessionRecord.id).where(
        SessionRecord.id == sid, SessionRecord.owner_user_id == owner, SessionRecord.channel == "web",
    ).with_for_update()) is None:
        raise ModelRoutingError("session_unavailable", "会话不存在或已失效", 404)


def generation_cancelled(session: Session, trace: UUID, sid: str) -> bool:
    return session.scalar(select(GenerationCancellation.generation_id).where(
        GenerationCancellation.generation_id == trace, GenerationCancellation.session_id == sid,
        GenerationCancellation.expires_at > datetime.now(UTC),
    )) is not None


def reserve(
    factory: Factory, target: ExternalTarget, owner: UUID, sid: str, mode: ExternalMode,
    trace: UUID, scopes: set[DataScope], once: set[DataScope] | None, tokens: int, deadline: float,
) -> None:
    now = datetime.now(UTC)
    model = target.model
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if tokens > model.max_input_tokens:
        raise ModelRoutingError("input_limit", "已授权外发上下文超过模型输入预算", 422)
    reserved = None if model.price is None else cost(model.price, tokens, model.max_output_tokens)
    user_budgets = settings.external_model_user_daily_budget_micros
    provider_budgets = settings.external_model_provider_daily_budget_micros
    system_budgets = settings.external_model_system_daily_budget_micros
    budgets_enabled = bool(user_budgets or provider_budgets or system_budgets)
    if budgets_enabled and model.price is None:
        raise ModelRoutingError("price_required", "跨模型费用预算需要已配置价格", 429)
    currency = model.price.currency if model.price is not None else None
    if budgets_enabled and (
        currency is None or any(currency not in budget for budget in (user_budgets, provider_budgets, system_budgets))
    ):
        raise ModelRoutingError("budget_currency_unconfigured", "此币种尚未配置完整的跨模型预算", 429)
    if model.request_cost_micros is not None and (reserved is None or reserved > model.request_cost_micros):
        raise ModelRoutingError("request_budget", "单次估算费用超过限制或缺少价格", 429)
    with factory() as session:
        lock_writes(session)
        if budgets_enabled and session.get_bind().dialect.name == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(130802)"))
        active_user = session.scalar(select(User).where(User.id == owner).with_for_update())
        session.scalar(select(ManagedProvider.id).where(ManagedProvider.id == model.provider).with_for_update())
        if active_user is None or not active_user.is_active:
            raise ModelRoutingError("account_inactive", "账号不可用", 403)
        active = available_target(session, target.model_id, mode, owner=owner)
        if active != target:
            raise ModelRoutingError("model_changed", "模型配置已变更，请重新选择", 409)
        if "question" not in scopes or not scopes.issubset(granted_scopes(session, active, owner, sid, mode, once)):
            raise ModelRoutingError("consent_required", "未授权向该供应商发送这些数据", 403)
        if generation_cancelled(session, trace, sid):
            raise ModelRoutingError("cancelled", "生成已取消", 409)
        if session.get(ExternalModelCall, trace) is not None:
            raise ModelRoutingError("duplicate_request", "此请求已提交，拒绝重复外发", 409)
        call = ExternalModelCall
        in_flight = session.scalar(select(func.count()).select_from(call).where(
            call.provider_id == model.provider, call.status == "reserved", call.expires_at > now,
        )) or 0
        if in_flight >= target.provider.max_concurrent:
            raise ModelRoutingError("concurrency_limit", "外部供应商并发已满", 429)
        daily = select(func.count()).select_from(call).where(call.started_at >= day)
        model_daily = daily.where(call.model_id == target.model_id)
        if ((session.scalar(daily.where(call.owner_id == owner)) or 0) >= settings.external_model_user_daily_calls
                or (session.scalar(model_daily) or 0) >= model.daily_calls
                or (session.scalar(model_daily.where(call.owner_id == owner)) or 0) >= model.user_daily_calls):
            raise ModelRoutingError("daily_calls", "已达到每日调用次数上限", 429)
        if model.daily_cost_micros is not None or model.user_daily_cost_micros is not None:
            if model.price is None or reserved is None:
                raise ModelRoutingError("price_required", "费用限制需要已配置价格", 429)
            daily_cost = select(func.sum(func.coalesce(call.cost_micros, call.reserved_micros))).where(
                call.started_at >= day, call.model_id == target.model_id,
            )
            incompatible = session.scalar(model_daily.where(
                (call.currency != model.price.currency) | call.currency.is_(None)
            ))
            if incompatible:
                raise ModelRoutingError("cost_unknown", "本日计价币种发生变化或有未知费用", 429)
            for limit, query in ((model.daily_cost_micros, daily_cost),
                                 (model.user_daily_cost_micros, daily_cost.where(call.owner_id == owner))):
                if limit is not None and (session.scalar(query) or 0) + reserved > limit:
                    raise ModelRoutingError("daily_cost", "已达到每日费用限制", 429)
        if budgets_enabled:
            assert currency is not None and reserved is not None
            dimensions = (
                ("user_daily_budget", user_budgets[currency], (call.owner_id == owner,)),
                ("provider_daily_budget", provider_budgets[currency], (call.provider_id == model.provider,)),
                ("system_daily_budget", system_budgets[currency], ()),
            )
            for code, limit, scope in dimensions:
                base_filters = (call.started_at >= day, *scope)
                unknown = session.scalar(select(call.trace_id).where(
                    *base_filters,
                    and_(
                        (call.currency.is_(None))
                        | and_(call.currency == currency, call.cost_micros.is_(None),
                               call.reserved_micros.is_(None))
                    ),
                ).limit(1))
                if unknown is not None:
                    raise ModelRoutingError("cost_unknown", "存在无法计入跨模型预算的调用费用", 429)
                spent = session.scalar(select(func.sum(func.coalesce(call.cost_micros, call.reserved_micros))).where(
                    *base_filters, call.currency == currency,
                )) or 0
                if spent + reserved > limit:
                    raise ModelRoutingError(code, "已达到跨模型每日费用预算", 429)
        session.add(call(
            trace_id=trace, owner_id=owner, session_id=sid, provider_id=model.provider, model_id=target.model_id,
            mode=mode, scopes=sorted(scopes), started_at=now, expires_at=now + timedelta(seconds=deadline + 10),
            status="reserved", metering="unknown", reserved_micros=reserved,
            currency=model.price.currency if model.price else None,
            price_version=model.price.version if model.price else None,
        ))
        session.commit()


def complete(factory: Factory, trace: UUID, target: ExternalTarget, outcome: str,
             elapsed_ms: int, metadata: dict[str, int | str | bool], error: str | None = None) -> None:
    def number(field: str) -> int | None:
        value = metadata.get(field)
        return value if type(value) is int and 0 <= value < 2**31 else None

    with factory() as session:
        row = session.get(ExternalModelCall, trace)
        if row is None:
            raise RuntimeError("External call cannot be accounted without its reservation")
        row.status, row.elapsed_ms, row.error = outcome, elapsed_ms, error
        row.input_tokens, row.output_tokens = number("prompt_tokens"), number("completion_tokens")
        row.total_tokens, row.cached_tokens = number("total_tokens"), number("prompt_cache_hit_tokens")
        if row.input_tokens is not None and row.output_tokens is not None:
            row.metering = "reported"
            if row.total_tokens is None and row.input_tokens + row.output_tokens < 2**31:
                row.total_tokens = row.input_tokens + row.output_tokens
            if target.model.price:
                row.cost_micros = cost(target.model.price, row.input_tokens, row.output_tokens, row.cached_tokens or 0)
        elif row.reserved_micros is not None:
            row.metering = "estimate"
        provider = session.get(ManagedProvider, row.provider_id)
        if provider is not None:
            if outcome == "succeeded":
                provider.last_success_at = datetime.now(UTC)
                provider.last_error = None
            elif outcome == "failed":
                provider.last_error = error
        session.commit()
