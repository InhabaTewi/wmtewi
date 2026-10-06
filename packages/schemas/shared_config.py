from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

ProviderMode = Literal['cloud', 'local_worker', 'prefer_local_with_cloud_fallback']
ProfileStatus = Literal['draft', 'active', 'archived']
_FORBIDDEN = {'api_key', 'token', 'authorization', 'password', 'secret_value', 'database_url'}

def reject_secret_fields(value: Any) -> Any:
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower().replace('-', '_') in _FORBIDDEN:
                raise ValueError('raw secret-like fields are not accepted')
            reject_secret_fields(item)
    elif isinstance(value, list):
        for item in value: reject_secret_fields(item)
    return value

class SharedConfigPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    history_limit: int | None = Field(default=None, ge=0, le=200)
    default_provider: str | None = None
    default_model: str | None = None
    default_display_model_id: str | None = None
    provider_mode: ProviderMode | None = None
    fallback_policy: dict[str, Any] | None = None
    timeout_config: dict[str, Any] | None = None
    retry_config: dict[str, Any] | None = None
    embedding_provider: str | None = None
    embedding_model: str | None = None
    embedding_dimension: int | None = Field(default=None, gt=0)
    memory_config: dict[str, Any] | None = None
    airi_modules: dict[str, Any] | None = None
    @model_validator(mode='after')
    def no_secrets(self): reject_secret_fields(self.model_dump(exclude_none=True)); return self

class ProfileWrite(BaseModel):
    profile_id: str = Field(min_length=1, max_length=128, pattern=r'^[a-zA-Z0-9_-]+$')
    name: str = Field(min_length=1, max_length=256)
    description: str | None = None
class ProfilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = None
class ProviderConfigPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: str | None = None
    default_model: str | None = None
    model_catalog: list[str] | None = None
    base_url: str | None = None
    base_url_secret_ref: str | None = None
    api_key_secret_ref: str | None = None
    api_key_env: str | None = None
    model_env: str | None = None
    disabled: bool | None = None
    requires_base_url: bool | None = None
    supports_custom_key: bool | None = None
    metadata: dict[str, Any] | None = None
    @model_validator(mode='after')
    def no_secrets(self): reject_secret_fields(self.model_dump(exclude_none=True)); return self

class ProfileRead(BaseModel):
    profile_id: str; name: str; description: str | None; is_active: bool; status: ProfileStatus; created_at: datetime; updated_at: datetime; archived_at: datetime | None
class ProviderConfigRead(BaseModel):
    provider_id: str; label: str | None; default_model: str | None; model_catalog: list[str]; base_url: str | None; base_url_secret_ref: str | None; api_key_secret_ref: str | None; api_key_env: str | None; model_env: str | None; disabled: bool; requires_base_url: bool; supports_custom_key: bool; metadata: dict[str, Any]; key_status: Literal['configured','missing']
class SharedConfigRead(BaseModel):
    history_limit: int; default_provider: str | None; default_model: str | None; default_display_model_id: str | None; provider_mode: ProviderMode; fallback_policy: dict[str, Any]; timeout_config: dict[str, Any]; retry_config: dict[str, Any]; embedding_provider: str | None; embedding_model: str | None; embedding_dimension: int; memory_config: dict[str, Any]; airi_modules: dict[str, Any]; active_profile_id: str | None
