from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


RoutingMode = Literal["LOCAL_ONLY", "EXTERNAL_ONLY", "HYBRID_AGENT"]
ExternalMode = Literal["EXTERNAL_ONLY", "HYBRID_AGENT"]
Assist = Literal["off", "auto", "manual"]
DataScope = Literal["question", "history", "memory", "knowledge", "file", "profile", "persona"]
ModelKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
TargetRevision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ScopeSet = Annotated[set[DataScope], Field(max_length=7)]


class RoutingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: RoutingMode = "LOCAL_ONLY"
    model: ModelKey | None = None
    assist: Assist = "off"
    wait_seconds: float = Field(default=8, ge=1, le=30)


class ConsentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: ModelKey
    mode: ExternalMode
    scopes: ScopeSet
    target_revision: TargetRevision | None = None


class ProviderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    protocol: Literal["openai", "dashscope", "gemini", "deepseek", "compatible"]
    endpoint: str = Field(min_length=8, max_length=300)
    secret_ref: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,48}$")
    enabled: bool = False
    internal: bool = False
    connect_timeout: float = Field(default=5, ge=1, le=20)
    read_timeout: float = Field(default=30, ge=1, le=90)
    health_retries: int = Field(default=0, ge=0, le=2)
    max_concurrent: int = Field(default=2, ge=1, le=30)


class Price(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["USD", "CNY"]
    version: str = Field(min_length=1, max_length=64)
    input_micros_per_million: int = Field(ge=0, le=10**10)
    output_micros_per_million: int = Field(ge=0, le=10**10)
    cached_micros_per_million: int | None = Field(default=None, ge=0, le=10**10)


class ModelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ModelKey
    remote_model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,126}$")
    alias: str = Field(min_length=1, max_length=100)
    enabled: bool = False
    default_for: set[ExternalMode] = Field(default_factory=set)
    allowed_user_ids: set[UUID] | None = Field(default=None, max_length=100)
    modes: set[ExternalMode] = Field(default_factory=set)
    allowed_scopes: ScopeSet = Field(default_factory=lambda: {"question"})
    response_format: Literal["json_object", "prompt"] = "json_object"
    token_parameter: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    # Vendor reasoning controls; reasoning text itself is never read or stored.
    reasoning: Literal["provider_default", "thinking_disabled", "effort_low"] = "provider_default"
    streaming: bool = False
    tools: bool = False
    vision: bool = False
    max_input_tokens: int = Field(default=8000, ge=256, le=100000)
    max_output_tokens: int = Field(default=1024, ge=64, le=16000)
    daily_calls: int = Field(default=30, ge=1, le=10000)
    user_daily_calls: int = Field(default=10, ge=1, le=10000)
    daily_cost_micros: int | None = Field(default=None, ge=0, le=10**12)
    user_daily_cost_micros: int | None = Field(default=None, ge=0, le=10**12)
    request_cost_micros: int | None = Field(default=None, ge=0, le=10**12)
    price: Price | None = None

    def permits_user(self, owner: UUID | None) -> bool:
        return self.allowed_user_ids is None or owner in self.allowed_user_ids
