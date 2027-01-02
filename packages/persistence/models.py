import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func, text
from pgvector.sqlalchemy import Vector

from packages.persistence.constants import DEFAULT_EMBEDDING_DIMENSION


class Base(DeclarativeBase):
    pass


class GTEMaintenanceGate(Base):
    __tablename__ = "gte_maintenance_gate"
    __table_args__ = (CheckConstraint("id = 1", name="ck_gte_maintenance_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)


class GTEMaintenanceRequest(Base):
    __tablename__ = "gte_maintenance_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TimestampedModel:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ManagedProvider(Base):
    __tablename__ = "managed_providers"

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(64))


class ManagedModel(Base):
    __tablename__ = "managed_models"

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("managed_providers.id"), index=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON)


class ModelRoutingPreference(Base):
    __tablename__ = "model_routing_preferences"

    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    options: Mapped[dict[str, Any]] = mapped_column(JSON)


class ExternalDataGrant(Base):
    __tablename__ = "external_data_grants"

    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    context_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    model_id: Mapped[str] = mapped_column(ForeignKey("managed_models.id"), primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), primary_key=True)
    scopes: Mapped[list[str]] = mapped_column(JSON)
    target_digest: Mapped[str] = mapped_column(String(64))


class ExternalModelCall(Base):
    __tablename__ = "external_model_calls"
    __table_args__ = (
        Index("ix_external_model_calls_user_time", "owner_id", "started_at"),
        Index("ix_external_model_calls_model_time", "model_id", "started_at"),
        Index("ix_external_model_calls_provider_state", "provider_id", "status"),
    )

    trace_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    model_id: Mapped[str] = mapped_column(String(63))
    provider_id: Mapped[str] = mapped_column(String(63))
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    session_id: Mapped[str] = mapped_column(String(256))
    mode: Mapped[str] = mapped_column(String(16))
    scopes: Mapped[list[str]] = mapped_column(JSON)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(String(64))
    elapsed_ms: Mapped[int | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    total_tokens: Mapped[int | None]
    cached_tokens: Mapped[int | None]
    metering: Mapped[str] = mapped_column(String(16))
    cost_micros: Mapped[int | None] = mapped_column(BigInteger)
    reserved_micros: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    price_version: Mapped[str | None] = mapped_column(String(64))


class PersonaVersion(TimestampedModel, Base):
    __tablename__ = "persona_versions"
    __table_args__ = (UniqueConstraint("persona_id", "version", name="uq_persona_versions_identity"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    persona_id: Mapped[str] = mapped_column(String(128), index=True)
    version: Mapped[str] = mapped_column(String(128))
    display_name: Mapped[str] = mapped_column(String(256))
    system_prompt: Mapped[str] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class PersonaReviewEvent(Base):
    __tablename__ = "persona_review_events"
    __table_args__ = (
        UniqueConstraint("persona_version_id", "channel", "revision", name="uq_persona_review_revision"),
        CheckConstraint("channel IN ('web', 'qq')", name="ck_persona_review_channel"),
        CheckConstraint("decision IN ('approved', 'rejected')", name="ck_persona_review_decision"),
        CheckConstraint("revision >= 1", name="ck_persona_review_revision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    persona_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("persona_versions.id"), index=True)
    channel: Mapped[str] = mapped_column(String(8))
    revision: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CharacterCard(TimestampedModel, Base):
    __tablename__ = "character_cards"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    card_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(256), index=True)
    nickname: Mapped[str | None] = mapped_column(String(256))
    creator: Mapped[str | None] = mapped_column(String(256))
    version: Mapped[str] = mapped_column(String(128), default="1.0")
    description: Mapped[str] = mapped_column(Text, default="")
    personality: Mapped[str] = mapped_column(Text, default="")
    scenario: Mapped[str] = mapped_column(Text, default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    post_history_instructions: Mapped[str] = mapped_column(Text, default="")
    greetings: Mapped[list[str]] = mapped_column(JSON, default=list)
    greetings_group_only: Mapped[list[str]] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    notes_multilingual: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    message_examples: Mapped[list[str]] = mapped_column(JSON, default=list)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    extensions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    provider_override: Mapped[str | None] = mapped_column(String(128))
    model_override: Mapped[str | None] = mapped_column(String(256))
    speech_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    vrm_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    live2d_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    is_default_debug: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_default_bot: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CharacterCardRevision(Base):
    __tablename__ = "character_card_revisions"
    __table_args__ = (UniqueConstraint("card_id", "revision_number", name="uq_character_card_revision"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("character_cards.id"), index=True)
    revision_number: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    note: Mapped[str | None] = mapped_column(String(512))


class CharacterScopeBinding(TimestampedModel, Base):
    __tablename__ = "character_scope_bindings"
    __table_args__ = (UniqueConstraint("scope", name="uq_character_scope_bindings_scope"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(256), index=True)
    binding_type: Mapped[str] = mapped_column(String(32), index=True)
    target_id: Mapped[str | None] = mapped_column(String(256))
    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("character_cards.id"), index=True)
    active_session_id: Mapped[str | None] = mapped_column(ForeignKey("sessions.id"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class DialogueSharedConfig(TimestampedModel, Base):
    __tablename__ = "dialogue_shared_configs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    active_profile_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dialogue_provider_profiles.id"))
    history_limit: Mapped[int] = mapped_column(Integer, default=30)
    default_provider: Mapped[str | None] = mapped_column(String(128))
    default_model: Mapped[str | None] = mapped_column(String(256))
    default_display_model_id: Mapped[str | None] = mapped_column(String(256))
    provider_mode: Mapped[str] = mapped_column(String(64), default="cloud")
    fallback_policy: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    timeout_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    retry_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    embedding_provider: Mapped[str | None] = mapped_column(String(128))
    embedding_model: Mapped[str | None] = mapped_column(String(256))
    embedding_dimension: Mapped[int] = mapped_column(Integer, default=1536)
    memory_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    airi_modules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class DialogueProviderProfile(TimestampedModel, Base):
    __tablename__ = "dialogue_provider_profiles"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    profile_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DialogueProviderConfig(TimestampedModel, Base):
    __tablename__ = "dialogue_provider_configs"
    __table_args__ = (UniqueConstraint("profile_id", "provider_id", name="uq_dialogue_provider_config"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dialogue_provider_profiles.id"), index=True)
    provider_id: Mapped[str] = mapped_column(String(128))
    label: Mapped[str | None] = mapped_column(String(256))
    default_model: Mapped[str | None] = mapped_column(String(256))
    model_catalog: Mapped[list[str]] = mapped_column(JSON, default=list)
    base_url: Mapped[str | None] = mapped_column(String(1024))
    base_url_secret_ref: Mapped[str | None] = mapped_column(String(256))
    api_key_secret_ref: Mapped[str | None] = mapped_column(String(256))
    api_key_env: Mapped[str | None] = mapped_column(String(256))
    model_env: Mapped[str | None] = mapped_column(String(256))
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_base_url: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_custom_key: Mapped[bool] = mapped_column(Boolean, default=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class DialogueConfigRevision(Base):
    __tablename__ = "dialogue_config_revisions"
    __table_args__ = (UniqueConstraint("target_type", "target_id", "revision_number", name="uq_dialogue_config_revision"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    target_type: Mapped[str] = mapped_column(String(32), index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(index=True)
    revision_number: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    note: Mapped[str | None] = mapped_column(String(512))


class User(TimestampedModel, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    display_name: Mapped[str] = mapped_column(String(256))
    username: Mapped[str | None] = mapped_column(String(128), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)
    auth_type: Mapped[str] = mapped_column(String(32), default="dev")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    role: Mapped[str] = mapped_column(String(32), default="viewer", index=True)


class AuthSession(TimestampedModel, Base):
    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    ip_hash: Mapped[str | None] = mapped_column(String(64))


class UserPasswordCredential(TimestampedModel, Base):
    __tablename__ = "user_password_credentials"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    password_algorithm: Mapped[str] = mapped_column(String(64))
    password_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    failed_attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserManagementAuditEvent(Base):
    __tablename__ = "user_management_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    target_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminOperationAuditEvent(Base):
    __tablename__ = "admin_operation_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(96), index=True)
    target: Mapped[str] = mapped_column(String(96), index=True)
    result: Mapped[str] = mapped_column(String(32))
    request_id: Mapped[str | None] = mapped_column(String(128), index=True)
    confirmation_matched: Mapped[bool] = mapped_column(Boolean, default=False)
    redacted_summary: Mapped[str] = mapped_column(String(512))
    error_code: Mapped[str | None] = mapped_column(String(64))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class OperationsAlert(TimestampedModel, Base):
    __tablename__ = "operations_alerts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    alert_key: Mapped[str] = mapped_column(String(128), unique=True)
    state: Mapped[str] = mapped_column(String(16), index=True)
    category: Mapped[str] = mapped_column(String(64))
    occurrences: Mapped[int] = mapped_column(Integer)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class OperationsAlertEvent(Base):
    __tablename__ = "operations_alert_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("operations_alerts.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(64))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class OAuthAccount(TimestampedModel, Base):
    __tablename__ = "oauth_accounts"
    __table_args__ = (UniqueConstraint("provider", "provider_subject", name="uq_oauth_accounts_provider_subject"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(64))
    provider_subject: Mapped[str] = mapped_column(String(256))
    display_name: Mapped[str | None] = mapped_column(String(256))


class ChannelEvent(TimestampedModel, Base):
    __tablename__ = "channel_events"
    __table_args__ = (UniqueConstraint("channel", "raw_event_id", name="uq_channel_events_channel_raw_event_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    channel: Mapped[str] = mapped_column(String(32), index=True)
    raw_event_id: Mapped[str] = mapped_column(String(256))
    channel_user_key: Mapped[str] = mapped_column(String(256), index=True)
    channel_session_key: Mapped[str] = mapped_column(String(256), index=True)
    bot_id: Mapped[str | None] = mapped_column(String(32), index=True)
    message_type: Mapped[str | None] = mapped_column(String(16))
    group_id: Mapped[str | None] = mapped_column(String(32), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    chat_session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    message_id: Mapped[str | None] = mapped_column(String(256), index=True)
    status: Mapped[str] = mapped_column(String(32), default="received", index=True)
    reply_content: Mapped[str | None] = mapped_column(Text)
    outbound_target: Mapped[str | None] = mapped_column(String(64))
    outbound_status: Mapped[str | None] = mapped_column(String(32), index=True)
    delivery_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_category: Mapped[str | None] = mapped_column(String(64))
    outbound_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outbound_error_code: Mapped[str | None] = mapped_column(String(64))
    outbound_message_id: Mapped[str | None] = mapped_column(String(64), index=True)
    trigger_reason: Mapped[str | None] = mapped_column(String(32))
    model_provider: Mapped[str | None] = mapped_column(String(64))


class QQGroupPolicy(TimestampedModel, Base):
    __tablename__ = "qq_group_policies"
    __table_args__ = (
        CheckConstraint("reply_mode IN ('off', 'mention', 'mention_or_keyword', 'all')", name="ck_qq_group_policy_mode"),
        CheckConstraint("cooldown_seconds BETWEEN 0 AND 3600", name="ck_qq_group_policy_cooldown"),
        CheckConstraint("per_minute_limit BETWEEN 1 AND 100", name="ck_qq_group_policy_minute_limit"),
    )

    group_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reply_mode: Mapped[str] = mapped_column(String(24), default="mention")
    nickname_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=0)
    per_minute_limit: Mapped[int] = mapped_column(Integer, default=10)
    user_allowlist: Mapped[list[str]] = mapped_column(JSON, default=list)
    user_blocklist: Mapped[list[str]] = mapped_column(JSON, default=list)
    admin_bypass_cooldown: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class QQEventTrace(Base):
    __tablename__ = "qq_event_traces"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    post_type: Mapped[str] = mapped_column(String(16))
    message_type: Mapped[str | None] = mapped_column(String(16))
    notice_type: Mapped[str | None] = mapped_column(String(64))
    bot_id: Mapped[str | None] = mapped_column(String(32))
    group_id: Mapped[str | None] = mapped_column(String(32), index=True)
    channel_user_key: Mapped[str | None] = mapped_column(String(32))
    message_id: Mapped[str | None] = mapped_column(String(64))
    raw_event_id: Mapped[str | None] = mapped_column(String(256))
    decision: Mapped[str] = mapped_column(String(24), index=True)
    reason: Mapped[str] = mapped_column(String(64))
    content_preview: Mapped[str | None] = mapped_column(String(200))
    channel_event_id: Mapped[uuid.UUID | None] = mapped_column()


class QQInboundBuffer(Base):
    __tablename__ = "qq_inbound_buffer"
    __table_args__ = (
        CheckConstraint(
            "state IN ('BUFFERED', 'CLAIMED', 'CONSUMED', 'RECALLED', 'DISCARDED')", name="ck_qq_inbound_buffer_state",
        ),
        Index("ix_qq_inbound_buffer_state_created", "state", "created_at"),
    )

    raw_event_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    batch_key: Mapped[str] = mapped_column(String(320), index=True)
    bot_id: Mapped[str] = mapped_column(String(32))
    message_id: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(16), default="BUFFERED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class QQRuntimePolicy(TimestampedModel, Base):
    __tablename__ = "qq_runtime_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_mode: Mapped[str] = mapped_column(String(16), default="LOCAL_ONLY")
    group_chat_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    external_analysis_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    outbound_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=True)
    daily_reply_limit: Mapped[int] = mapped_column(Integer, default=200)
    per_minute_reply_limit: Mapped[int] = mapped_column(Integer, default=5)
    batch_window_ms: Mapped[int | None] = mapped_column(Integer)
    batch_max_wait_ms: Mapped[int | None] = mapped_column(Integer)
    batch_max_items: Mapped[int | None] = mapped_column(Integer)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class QQIdentityBinding(Base):
    __tablename__ = "qq_identity_bindings"
    __table_args__ = (UniqueConstraint("user_id", name="uq_qq_identity_bindings_user"),)

    provider_subject: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    bound_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class QQBindingChallenge(Base):
    __tablename__ = "qq_binding_challenges"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    qq_subject: Mapped[str | None] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    qq_proof_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class QQBindingAttempt(Base):
    __tablename__ = "qq_binding_attempts"
    __table_args__ = (
        UniqueConstraint("raw_event_id", name="uq_qq_binding_attempts_raw_event_id"),
        Index("ix_qq_binding_attempts_subject_time", "channel_user_key", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    channel_user_key: Mapped[str] = mapped_column(String(32))
    raw_event_id: Mapped[str] = mapped_column(String(256))
    succeeded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class SessionRecord(TimestampedModel, Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(256), primary_key=True)
    channel: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str] = mapped_column(String(256), index=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    channel_user_key: Mapped[str | None] = mapped_column(String(256), index=True)
    title: Mapped[str | None] = mapped_column(String(256))
    persona_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("persona_versions.id"))


class DialogueDebugSession(TimestampedModel, Base):
    __tablename__ = "dialogue_debug_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), unique=True, index=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    scope: Mapped[str] = mapped_column(String(128), index=True)
    card_id: Mapped[str | None] = mapped_column(String(128), index=True)


class DialogueDebugAuditEvent(Base):
    __tablename__ = "dialogue_debug_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    action: Mapped[str] = mapped_column(String(32), index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(256), index=True)
    scope: Mapped[str | None] = mapped_column(String(128))
    card_id: Mapped[str | None] = mapped_column(String(128))
    result: Mapped[str] = mapped_column(String(32), index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(TimestampedModel, Base):
    __tablename__ = "messages"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    trace_id: Mapped[uuid.UUID | None] = mapped_column(index=True)


class MemoryAtomRecord(TimestampedModel, Base):
    __tablename__ = "memory_atoms"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    type: Mapped[str] = mapped_column(String(64))
    subject_id: Mapped[str | None] = mapped_column(String(256), index=True)
    object_id: Mapped[str | None] = mapped_column(String(256))
    persona_id: Mapped[str | None] = mapped_column(String(128), index=True)
    session_id: Mapped[str | None] = mapped_column(String(256), index=True)
    content: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(String(256), index=True)
    importance: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    source_event_id: Mapped[uuid.UUID | None]
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    group_key: Mapped[str | None] = mapped_column(String(256))
    active_fact_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    forgotten_fact_key: Mapped[str | None] = mapped_column(String(64), index=True)
    source_runtime_mode: Mapped[str] = mapped_column(String(16))
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("memory_atoms.id"))


class PersonalMemoryEmbedding(Base):
    __tablename__ = "personal_memory_embeddings"

    memory_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("memory_atoms.id", ondelete="CASCADE"), primary_key=True)
    embedding_model: Mapped[str] = mapped_column(String(256))
    embedding: Mapped[list[float]] = mapped_column(Vector(DEFAULT_EMBEDDING_DIMENSION).with_variant(JSON, "sqlite"))


class PersonalMemoryPreference(Base):
    __tablename__ = "personal_memory_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    policy: Mapped[str] = mapped_column(String(24))


class PersonalWork(TimestampedModel, Base):
    __tablename__ = "personal_work"
    __table_args__ = (
        Index("ix_personal_work_dispatch", "state", "available_at"),
        Index("ix_personal_work_owner", "owner_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))
    target_id: Mapped[uuid.UUID]
    dedup_key: Mapped[str] = mapped_column(String(64), unique=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(Integer)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[uuid.UUID | None]
    error: Mapped[str | None] = mapped_column(String(64))
    result_id: Mapped[uuid.UUID | None]


class PersonalSessionSummary(Base):
    __tablename__ = "personal_session_summaries"

    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source_ids: Mapped[list[str]] = mapped_column(JSON)


class MemoryLink(Base):
    __tablename__ = "memory_links"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("memory_atoms.id"), primary_key=True)
    target_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("memory_atoms.id"), primary_key=True)
    relation: Mapped[str] = mapped_column(String(64), primary_key=True)


class FixedQASet(TimestampedModel, Base):
    __tablename__ = "fixed_qa_sets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    character_key: Mapped[str] = mapped_column(String(128), index=True)
    name: Mapped[str] = mapped_column(String(256))
    source: Mapped[str] = mapped_column(String(128))
    import_version: Mapped[str] = mapped_column(String(64), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class FixedQAEntry(TimestampedModel, Base):
    __tablename__ = "fixed_qa_entries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fixed_qa_sets.id"), index=True)
    character_key: Mapped[str] = mapped_column(String(128), index=True)
    question: Mapped[str] = mapped_column(Text)
    trigger: Mapped[str] = mapped_column(String(256))
    answer: Mapped[str] = mapped_column(Text)
    match_type: Mapped[str] = mapped_column(String(32), index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0, index=True)
    category: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    source_file: Mapped[str | None] = mapped_column(String(256))
    source_ref: Mapped[str | None] = mapped_column(String(256))
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class MemoryWorkspaceRevision(Base):
    __tablename__ = "memory_workspace_revisions"
    __table_args__ = (UniqueConstraint("view_type", "record_id", "revision_number", name="uq_memory_workspace_revision"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    view_type: Mapped[str] = mapped_column(String(32), index=True)
    record_id: Mapped[str] = mapped_column(String(256), index=True)
    revision_number: Mapped[int] = mapped_column(Integer)
    before_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    after_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    changed_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    record_hash_before: Mapped[str] = mapped_column(String(64))
    record_hash_after: Mapped[str] = mapped_column(String(64))
    edited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    edited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reason: Mapped[str | None] = mapped_column(String(512))
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class MemoryWorkspaceAuditEvent(Base):
    __tablename__ = "memory_workspace_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    action: Mapped[str] = mapped_column(String(32), index=True)
    view_type: Mapped[str] = mapped_column(String(32), index=True)
    record_id: Mapped[str | None] = mapped_column(String(256), index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    scope: Mapped[str | None] = mapped_column(String(256))
    session_id: Mapped[str | None] = mapped_column(String(256))
    card_id: Mapped[str | None] = mapped_column(String(128))
    result: Mapped[str] = mapped_column(String(32), index=True)
    reason: Mapped[str | None] = mapped_column(String(512))
    changed_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    request_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class SearchCache(TimestampedModel, Base):
    __tablename__ = "search_cache"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    cache_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    query_hash: Mapped[str] = mapped_column(String(64), index=True)
    query_preview: Mapped[str] = mapped_column(String(256))
    mode: Mapped[str] = mapped_column(String(32), index=True)
    response_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    cached_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class SearchDocument(TimestampedModel, Base):
    __tablename__ = "search_documents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    url_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    url_masked: Mapped[str] = mapped_column(String(1024))
    title: Mapped[str] = mapped_column(String(512))
    source_name: Mapped[str] = mapped_column(String(256), index=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    content_preview: Mapped[str] = mapped_column(String(512))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class SearchEvidence(TimestampedModel, Base):
    __tablename__ = "search_evidence"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(512))
    url_hash: Mapped[str] = mapped_column(String(64), index=True)
    url_masked: Mapped[str] = mapped_column(String(1024))
    source_name: Mapped[str] = mapped_column(String(256), index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    snippet: Mapped[str] = mapped_column(String(1024))
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    credibility_score: Mapped[float] = mapped_column(Float)
    freshness_score: Mapped[float] = mapped_column(Float)
    relevance_score: Mapped[float] = mapped_column(Float)
    quality_score: Mapped[float] = mapped_column(Float)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class SearchSource(TimestampedModel, Base):
    __tablename__ = "search_sources"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256), unique=True, index=True)
    source_type: Mapped[str] = mapped_column(String(32), index=True)
    url_masked: Mapped[str] = mapped_column(String(1024))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    secret_ref: Mapped[str | None] = mapped_column(String(256))
    schedule_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class SearchCrawlTask(TimestampedModel, Base):
    __tablename__ = "search_crawl_tasks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("search_sources.id"), index=True)
    mode: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(512))
    result_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class KnowledgeDocument(TimestampedModel, Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        Index(
            "uq_knowledge_document_global_version",
            "source_uri",
            "version",
            unique=True,
            postgresql_where=text("collection_id IS NULL"),
            sqlite_where=text("collection_id IS NULL"),
        ),
        Index(
            "uq_knowledge_document_collection_version",
            "collection_id",
            "source_uri",
            "version",
            unique=True,
            postgresql_where=text("collection_id IS NOT NULL"),
            sqlite_where=text("collection_id IS NOT NULL"),
        ),
        Index(
            "uq_knowledge_document_active_collection_source",
            "collection_id",
            "source_uri",
            unique=True,
            postgresql_where=text("collection_id IS NOT NULL AND collection_active"),
            sqlite_where=text("collection_id IS NOT NULL AND collection_active"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    collection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("knowledge_collections.id"), nullable=True, index=True
    )
    source_uri: Mapped[str] = mapped_column(String(1024), index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    collection_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    content: Mapped[str] = mapped_column(Text)


class KnowledgeCollection(Base):
    __tablename__ = "knowledge_collections"
    __table_args__ = (
        UniqueConstraint("owner_principal_id", "name", name="uq_knowledge_collection_owner_name"),
        UniqueConstraint("owner_user_id", "name", name="uq_knowledge_collection_user_name"),
        CheckConstraint(
            "(owner_principal_id IS NULL) <> (owner_user_id IS NULL)",
            name="ck_knowledge_collection_single_owner",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_principal_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class KnowledgeChunk(TimestampedModel, Base):
    __tablename__ = "knowledge_chunks"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("knowledge_documents.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)


class KnowledgeEmbedding(Base):
    __tablename__ = "knowledge_embeddings"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    chunk_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("knowledge_chunks.id"), unique=True)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(DEFAULT_EMBEDDING_DIMENSION).with_variant(JSON, "sqlite")
    )
    embedding_model: Mapped[str] = mapped_column(String(256))


class BehaviorExample(TimestampedModel, Base):
    __tablename__ = "behavior_examples"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    persona_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("persona_versions.id"))
    input_text: Mapped[str] = mapped_column(Text)
    output_text: Mapped[str] = mapped_column(Text)


class InteractionTrace(TimestampedModel, Base):
    __tablename__ = "interaction_traces"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column(index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class Feedback(TimestampedModel, Base):
    __tablename__ = "feedback"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interaction_traces.id"), index=True)
    rating: Mapped[int | None] = mapped_column(Integer)
    corrected_response: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class TrainingCandidate(TimestampedModel, Base):
    __tablename__ = "training_candidates"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interaction_traces.id"), unique=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(Text)


class DatasetSnapshot(TimestampedModel, Base):
    __tablename__ = "dataset_snapshots"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[str] = mapped_column(String(256), unique=True)
    dvc_rev: Mapped[str] = mapped_column(String(256))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)


class TrainingJob(TimestampedModel, Base):
    __tablename__ = "training_jobs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    # --- T09-25D real QLoRA orchestration columns ---------------------------
    # ``training_mode`` isolates MOCK vs REAL so simulated progress can never be
    # mistaken for real training. Orchestration state (worker binding, claim
    # lease, cancellation) is persisted in columns so it survives a restart.
    training_mode: Mapped[str] = mapped_column(String(16), default="mock", index=True)
    target_worker_id: Mapped[str | None] = mapped_column(String(128), index=True)
    claimed_by_worker_id: Mapped[str | None] = mapped_column(String(128), index=True)
    claim_token: Mapped[str | None] = mapped_column(String(256))
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_category: Mapped[str | None] = mapped_column(String(64))
    # --- T09-25D-R1 CANARY execution authorization ---------------------------
    # A CANARY job must carry an explicit, auditable, single-execution
    # authorization (bound to this job via its id) before it can be approved,
    # queued, or claimed. Authorization is revocable and window-bounded.
    canary_execution_authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canary_execution_authorized_by: Mapped[str | None] = mapped_column(String(128))
    canary_execution_revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canary_execution_consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canary_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canary_window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrainingRun(TimestampedModel, Base):
    __tablename__ = "training_runs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("training_jobs.id"))
    status: Mapped[str] = mapped_column(String(32))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)


class TrainingMetric(TimestampedModel, Base):
    """Persistent, source-annotated training metrics reported by a worker.

    One row per reported progress sample. ``source`` records which worker and
    claim reported the sample, so metrics can never be fabricated by a client
    without an authenticated claim.
    """

    __tablename__ = "training_metrics"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    training_job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("training_jobs.id"), index=True)
    source_worker_id: Mapped[str] = mapped_column(String(128), index=True)
    current_step: Mapped[int] = mapped_column(Integer, default=0)
    total_steps: Mapped[int | None] = mapped_column(Integer)
    training_loss: Mapped[float | None] = mapped_column(Float)
    validation_loss: Mapped[float | None] = mapped_column(Float)
    learning_rate: Mapped[float | None] = mapped_column(Float)
    gradient_norm: Mapped[float | None] = mapped_column(Float)
    elapsed_seconds: Mapped[float | None] = mapped_column(Float)
    estimated_remaining_seconds: Mapped[float | None] = mapped_column(Float)
    gpu_peak_memory_mb: Mapped[float | None] = mapped_column(Float)
    checkpoint_count: Mapped[int] = mapped_column(Integer, default=0)
    current_status: Mapped[str | None] = mapped_column(String(32))
    error_category: Mapped[str | None] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AdapterArtifact(TimestampedModel, Base):
    """Controlled registration of a QLoRA adapter produced by a training job.

    Adapter bytes may reach tens of MB (or larger), so the artifact is registered
    by metadata (SHA-256, size, storage location) and never inlined into JSON.
    ``verification_status`` tracks independent integrity verification; an adapter
    is never auto-promoted to a production model.
    """

    __tablename__ = "adapter_artifacts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    artifact_id: Mapped[str] = mapped_column(String(256), unique=True, index=True)
    training_job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("training_jobs.id"), index=True)
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_versions.id"), index=True)
    base_model_id: Mapped[str] = mapped_column(String(256), index=True)
    base_model_revision: Mapped[str | None] = mapped_column(String(256))
    adapter_type: Mapped[str] = mapped_column(String(32), default="lora")
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    dataset_version: Mapped[str | None] = mapped_column(String(128))
    training_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    training_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    storage_location: Mapped[str | None] = mapped_column(String(1024))
    verification_status: Mapped[str] = mapped_column(String(32), default="unverified", index=True)


class ModelVersion(TimestampedModel, Base):
    __tablename__ = "model_versions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    model_id: Mapped[str] = mapped_column(String(256), index=True)
    version: Mapped[str] = mapped_column(String(256))
    alias: Mapped[str | None] = mapped_column(String(32), index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class EvalRun(TimestampedModel, Base):
    __tablename__ = "eval_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    eval_name: Mapped[str] = mapped_column(String(256))
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_versions.id"), index=True)
    model_version_label: Mapped[str | None] = mapped_column(String(256))
    dataset_id: Mapped[str] = mapped_column(String(256), index=True)
    eval_type: Mapped[str] = mapped_column(String(32))
    eval_mode: Mapped[str] = mapped_column(String(32), default="raw_model")
    status: Mapped[str] = mapped_column(String(32), index=True, default="created")
    score: Mapped[float | None] = mapped_column(Float)
    pass_count: Mapped[int] = mapped_column(Integer, default=0)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
    report_path: Mapped[str | None] = mapped_column(String(512))
    comparison_group: Mapped[str | None] = mapped_column(String(256), index=True)
    dispatch_meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class EvalCaseResult(TimestampedModel, Base):
    __tablename__ = "eval_case_results"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    eval_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eval_runs.id"), index=True)
    case_index: Mapped[int] = mapped_column(Integer)
    input: Mapped[str] = mapped_column(Text)
    expected: Mapped[str | None] = mapped_column(Text)
    rubric: Mapped[list[str]] = mapped_column(JSON, default=list)
    actual_response: Mapped[str | None] = mapped_column(Text)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    score: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    token_usage: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    inference_provider: Mapped[str | None] = mapped_column(String(64))
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    result_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_category: Mapped[str | None] = mapped_column(String(64))
    evaluation_method: Mapped[str | None] = mapped_column(String(32))
    inference_job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("inference_jobs.id"))
    manual_score: Mapped[float | None] = mapped_column(Float)
    manual_note: Mapped[str | None] = mapped_column(Text)


class EvalManualReview(Base):
    __tablename__ = "eval_manual_reviews"
    __table_args__ = (
        UniqueConstraint("case_id", "revision", name="uq_eval_manual_review_revision"),
        CheckConstraint("revision >= 1", name="ck_eval_manual_review_revision"),
        CheckConstraint("score >= 0 AND score <= 5", name="ck_eval_manual_review_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eval_case_results.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkerNode(TimestampedModel, Base):
    __tablename__ = "worker_nodes"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    worker_id: Mapped[str] = mapped_column(String(128), unique=True)
    node_name: Mapped[str] = mapped_column(String(256), unique=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="REGISTERING")
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    worker_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gpu_name: Mapped[str | None] = mapped_column(String(256))
    gpu_count: Mapped[int | None] = mapped_column(Integer)
    vram_total_mb: Mapped[int | None] = mapped_column(Integer)
    vram_used_mb: Mapped[int | None] = mapped_column(Integer)
    vram_free_mb: Mapped[int | None] = mapped_column(Integer)
    gpu_utilization_percent: Mapped[float | None] = mapped_column(Float)
    gpu_temperature_c: Mapped[float | None] = mapped_column(Float)
    loaded_model: Mapped[str | None] = mapped_column(String(256))
    model_version: Mapped[str | None] = mapped_column(String(256))
    model_alias: Mapped[str | None] = mapped_column(String(128))
    capability_statuses: Mapped[dict[str, str] | None] = mapped_column(JSON)
    current_task_id: Mapped[str | None] = mapped_column(String(128))
    service_version: Mapped[str | None] = mapped_column(String(64))
    last_error_category: Mapped[str | None] = mapped_column(String(64))
    # Admin-controlled enable/disable toggle. NOT reported by the worker and NOT
    # overwritten by ``WorkerRegistryService._apply_metadata`` so heartbeats and
    # re-registration preserve the operator's decision.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)


class WorkerTelemetrySample(Base):
    __tablename__ = "worker_telemetry_samples"
    __table_args__ = (
        Index("ix_worker_telemetry_samples_worker_time", "worker_id", "observed_at"),
        Index("ix_worker_telemetry_samples_observed_at", "observed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    worker_id: Mapped[str] = mapped_column(ForeignKey("worker_nodes.worker_id"))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32))
    gpu_utilization_percent: Mapped[float | None] = mapped_column(Float)
    gpu_temperature_c: Mapped[float | None] = mapped_column(Float)
    vram_used_mb: Mapped[int | None] = mapped_column(Integer)
    vram_total_mb: Mapped[int | None] = mapped_column(Integer)
    current_task_id: Mapped[str | None] = mapped_column(String(128))
    capabilities: Mapped[list[str] | None] = mapped_column(JSON)
    capability_statuses: Mapped[dict[str, str] | None] = mapped_column(JSON)


class WorkerControlTask(TimestampedModel, Base):
    __tablename__ = "worker_control_tasks"
    __table_args__ = (
        UniqueConstraint("worker_id", "idempotency_key", name="uq_worker_control_task_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    worker_id: Mapped[str] = mapped_column(ForeignKey("worker_nodes.worker_id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    capability: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), index=True, default="PENDING")
    idempotency_key: Mapped[str] = mapped_column(String(128))
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_category: Mapped[str | None] = mapped_column(String(64))


class IsolatedControlDeclaration(Base):
    __tablename__ = "isolated_control_declarations"

    worker_id: Mapped[str] = mapped_column(ForeignKey("worker_nodes.worker_id"), primary_key=True)
    state: Mapped[str] = mapped_column(String(16))
    declared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IsolatedControlTask(TimestampedModel, Base):
    __tablename__ = "isolated_control_tasks"
    __table_args__ = (
        UniqueConstraint("worker_id", "idempotency_key", name="uq_isolated_control_task_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    worker_id: Mapped[str] = mapped_column(ForeignKey("worker_nodes.worker_id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_category: Mapped[str | None] = mapped_column(String(64))


class IsolatedControlEvent(Base):
    __tablename__ = "isolated_control_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    worker_id: Mapped[str] = mapped_column(ForeignKey("worker_nodes.worker_id"), index=True)
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("isolated_control_tasks.id"))
    actor_kind: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[str] = mapped_column(String(128))
    event: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class R12C13ServiceCredential(Base):
    __tablename__ = "r12c13_service_credentials"
    __table_args__ = (
        CheckConstraint(
            "scope IN ('r12c13.synthetic', 'r12c16.knowledge.synthetic')",
            name="ck_r12c13_service_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExternalChatReservation(Base):
    __tablename__ = "external_chat_reservations"
    __table_args__ = (
        UniqueConstraint("principal_kind", "principal_id", "key_digest", name="uq_external_chat_principal_key"),
        UniqueConstraint("trace_id", name="uq_external_chat_reservation_trace"),
        CheckConstraint("principal_kind IN ('user', 'service')", name="ck_external_chat_principal_kind"),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    trace_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    principal_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(128), nullable=False)
    key_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InferenceJob(TimestampedModel, Base):
    __tablename__ = "inference_jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(index=True)
    trace_id: Mapped[uuid.UUID] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    job_type: Mapped[str] = mapped_column(String(32), default="local_inference", index=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    target_worker_id: Mapped[str] = mapped_column(String(128), index=True)
    model_alias: Mapped[str | None] = mapped_column(String(128))
    model_version_requirement: Mapped[str | None] = mapped_column(String(256))
    max_retries: Mapped[int] = mapped_column(Integer, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    result_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(512))
    claimed_by_worker_id: Mapped[str | None] = mapped_column(String(128))
    claim_token: Mapped[str | None] = mapped_column(String(256))
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GenerationCancellation(Base):
    """A cancellation marker recorded before the matching inference job exists.

    When a user cancels a generation before the send request has finished
    assembling context and created its job, ``cancel_by_generation`` records one
    of these. ``InferenceJobService.create`` consumes the marker and creates the
    job directly in the CANCELLED state so the late-arriving generation never runs.
    """

    __tablename__ = "generation_cancellations"

    generation_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    cancelled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class R12C13RequestExecution(Base):
    __tablename__ = "r12c13_request_executions"

    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("external_chat_reservations.request_id"), primary_key=True
    )
    trace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interaction_traces.id"), unique=True, nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inference_jobs.id"), unique=True, nullable=False
    )


class R12ReviewMode(TimestampedModel, Base):
    __tablename__ = "r12_review_modes"
    __table_args__ = (
        UniqueConstraint("scope_key", name="uq_r12_review_modes_scope_key"),
        CheckConstraint("scope_type IN ('global', 'group', 'private')", name="ck_r12_review_modes_scope_type"),
        CheckConstraint("mode IN ('off', 'review', 'training_only')", name="ck_r12_review_modes_mode"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scope_key: Mapped[str] = mapped_column(String(320))
    scope_type: Mapped[str] = mapped_column(String(16))
    scope_id: Mapped[str | None] = mapped_column(String(256))
    mode: Mapped[str] = mapped_column(String(16), default="off")
    passive_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    proactive_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class R12ReviewEvent(Base):
    __tablename__ = "r12_review_events"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_r12_review_events_dedupe_key"),
        CheckConstraint(
            "status IN ('pending', 'generating', 'review_pending', 'training_only', 'generation_failed', "
            "'decided', 'ignored', 'expired')",
            name="ck_r12_review_events_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    dedupe_key: Mapped[str] = mapped_column(String(64))
    connection_identity: Mapped[str] = mapped_column(String(128), index=True)
    self_id: Mapped[str] = mapped_column(String(128))
    event_type: Mapped[str] = mapped_column(String(32))
    message_type: Mapped[str] = mapped_column(String(16))
    session_id: Mapped[str] = mapped_column(String(256), index=True)
    target_id: Mapped[str] = mapped_column(String(128))
    message_id: Mapped[str] = mapped_column(String(256))
    review_mode: Mapped[str] = mapped_column(String(16), default="review")
    input_text: Mapped[str] = mapped_column(Text)
    source_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    context_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    persona_id: Mapped[str | None] = mapped_column(String(128))
    persona_version: Mapped[str | None] = mapped_column(String(128))
    model_version: Mapped[str | None] = mapped_column(String(256))
    generation_parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    is_proactive: Mapped[bool] = mapped_column(Boolean, default=False)
    proactive_intent: Mapped[str | None] = mapped_column(Text)
    generation_lease_token: Mapped[str | None] = mapped_column(String(36))
    generation_lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class R12ReviewCandidate(Base):
    __tablename__ = "r12_review_candidates"
    __table_args__ = (
        UniqueConstraint("review_event_id", "generation", "source_order", name="uq_r12_candidate_source_order"),
        UniqueConstraint("review_event_id", "generation", "display_order", name="uq_r12_candidate_display_order"),
        CheckConstraint("generation >= 1", name="ck_r12_candidate_generation"),
        CheckConstraint("source_order BETWEEN 1 AND 4", name="ck_r12_candidate_source_order"),
        CheckConstraint("display_order BETWEEN 1 AND 4", name="ck_r12_candidate_display_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    review_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_events.id"), index=True)
    generation: Mapped[int] = mapped_column(Integer)
    source_order: Mapped[int] = mapped_column(Integer)
    display_order: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str | None] = mapped_column(String(256))
    generation_parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    preference_score: Mapped[float | None] = mapped_column(Float)
    ranking_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    ranker_version: Mapped[str | None] = mapped_column(String(64))
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    invalid_reason: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12ReviewDecision(Base):
    __tablename__ = "r12_review_decisions"
    __table_args__ = (
        UniqueConstraint("review_event_id", name="uq_r12_review_decisions_event"),
        CheckConstraint(
            "decision_kind IN ('candidate', 'free_text', 'edited', 'not_send', 'training_only', 'silence')",
            name="ck_r12_review_decision_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    review_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_events.id"), index=True)
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("r12_review_candidates.id"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    reviewer_qq_user_id: Mapped[str | None] = mapped_column(String(128), index=True)
    decision_kind: Mapped[str] = mapped_column(String(16))
    final_text: Mapped[str | None] = mapped_column(Text)
    send_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12ReviewOutbox(Base):
    __tablename__ = "r12_review_outbox"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_r12_review_outbox_idempotency"),
        UniqueConstraint("decision_id", name="uq_r12_review_outbox_decision"),
        Index(
            "uq_r12_review_outbox_external_message",
            "connection_identity",
            "external_message_id",
            unique=True,
        ),
        CheckConstraint("target_type IN ('private', 'group')", name="ck_r12_review_outbox_target_type"),
        CheckConstraint("message_class IN ('normal', 'system', 'operation')", name="ck_r12_review_outbox_message_class"),
        CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'unknown', 'cancelled')",
            name="ck_r12_review_outbox_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(256))
    connection_identity: Mapped[str] = mapped_column(String(128), index=True)
    review_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("r12_review_events.id"), index=True)
    decision_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("r12_review_decisions.id"))
    target_type: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[str] = mapped_column(String(128))
    message_class: Mapped[str] = mapped_column(String(16), default="normal")
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    external_message_id: Mapped[str | None] = mapped_column(String(256))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class R12ReviewFeedback(Base):
    __tablename__ = "r12_review_feedback"
    __table_args__ = (
        UniqueConstraint("review_event_id", name="uq_r12_review_feedback_event"),
        CheckConstraint(
            "decision_kind IN ('candidate', 'free_text', 'edited', 'not_send', 'training_only', 'silence')",
            name="ck_r12_review_feedback_decision_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    review_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_events.id"), index=True)
    trace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction_traces.id"), index=True)
    context_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    candidates_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    selected_candidate_order: Mapped[int | None] = mapped_column(Integer)
    free_text: Mapped[str | None] = mapped_column(Text)
    persona_version: Mapped[str | None] = mapped_column(String(128))
    model_version: Mapped[str | None] = mapped_column(String(256))
    reviewer_qq_user_id: Mapped[str | None] = mapped_column(String(128))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decision_kind: Mapped[str] = mapped_column(String(16))
    message_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    proactive_approved: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12PreferenceScope(TimestampedModel, Base):
    __tablename__ = "r12_preference_scopes"
    __table_args__ = (
        UniqueConstraint("scope_type", "scope_key", name="uq_r12_preference_scope_identity"),
        CheckConstraint(
            "scope_type IN ('session', 'user', 'group_user', 'global')",
            name="ck_r12_preference_scope_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scope_type: Mapped[str] = mapped_column(String(16))
    scope_key: Mapped[str] = mapped_column(String(64))
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class R12PreferenceVersion(Base):
    __tablename__ = "r12_preference_versions"
    __table_args__ = (
        UniqueConstraint("scope_id", "version", name="uq_r12_preference_version"),
        CheckConstraint("version >= 1", name="ck_r12_preference_version_number"),
        CheckConstraint("status IN ('current', 'superseded')", name="ck_r12_preference_version_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scope_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_preference_scopes.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="current")
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_feedback_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("r12_review_feedback.id"), index=True
    )
    restored_from_version: Mapped[int | None] = mapped_column(Integer)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12PreferenceAnalysis(Base):
    __tablename__ = "r12_preference_analyses"
    __table_args__ = (
        UniqueConstraint("review_feedback_id", name="uq_r12_preference_analysis_feedback"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    review_feedback_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_feedback.id"), index=True)
    topic_type: Mapped[str] = mapped_column(String(32))
    analysis: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12PreferenceEvidence(Base):
    __tablename__ = "r12_preference_evidence"
    __table_args__ = (
        UniqueConstraint(
            "review_feedback_id",
            "scope_id",
            "signal_key",
            "signal_value",
            "topic_type",
            name="uq_r12_preference_evidence_signal",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    review_feedback_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_feedback.id"), index=True)
    scope_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_preference_scopes.id"), index=True)
    preference_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("r12_preference_versions.id"), index=True
    )
    signal_key: Mapped[str] = mapped_column(String(48))
    signal_value: Mapped[str] = mapped_column(String(64))
    topic_type: Mapped[str] = mapped_column(String(32), default="general")
    confidence: Mapped[float] = mapped_column(Float)
    evidence_type: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12PreferenceConfig(Base):
    __tablename__ = "r12_preference_config"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    ranking_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    prompt_adaptation_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    ranker_version: Mapped[str] = mapped_column(String(64), default="r12b-rules-v1")
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class R12TrainingSample(Base):
    __tablename__ = "r12_training_samples"
    __table_args__ = (
        UniqueConstraint("review_feedback_id", "sample_type", name="uq_r12_training_sample_feedback_type"),
        CheckConstraint(
            "sample_type IN ('sft', 'dpo', 'proactive', 'ranking')",
            name="ck_r12_training_sample_type",
        ),
        CheckConstraint(
            "status IN ('pending_review', 'approved', 'rejected', 'frozen')",
            name="ck_r12_training_sample_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    review_feedback_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_feedback.id"), index=True)
    sample_type: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending_review", index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    quality_flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    frozen_dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("r12_training_datasets.id"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12TrainingDataset(Base):
    __tablename__ = "r12_training_datasets"
    __table_args__ = (
        UniqueConstraint("dataset_kind", "version", name="uq_r12_training_dataset_version"),
        CheckConstraint("dataset_kind IN ('sft', 'dpo', 'proactive', 'ranking')", name="ck_r12_dataset_kind"),
        CheckConstraint("status IN ('frozen', 'exported')", name="ck_r12_dataset_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    dataset_kind: Mapped[str] = mapped_column(String(16))
    version: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="frozen")
    sample_count: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    local_model_dataset_id: Mapped[str | None] = mapped_column(String(256))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12PreferenceEvalRun(Base):
    __tablename__ = "r12_preference_eval_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    dataset_version: Mapped[str] = mapped_column(String(64))
    seed: Mapped[int] = mapped_column(Integer)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    cases: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12Reviewer(Base):
    __tablename__ = "r12_reviewers"
    __table_args__ = (
        UniqueConstraint("connection_identity", "qq_user_id", name="uq_r12_reviewers_identity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    connection_identity: Mapped[str] = mapped_column(String(128), index=True)
    qq_user_id: Mapped[str] = mapped_column(String(128), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class R12ReviewMessageRef(Base):
    __tablename__ = "r12_review_message_refs"
    __table_args__ = (
        UniqueConstraint("connection_identity", "message_id", name="uq_r12_review_message_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    connection_identity: Mapped[str] = mapped_column(String(128))
    message_id: Mapped[str] = mapped_column(String(256))
    review_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("r12_review_events.id"), index=True)
    reviewer_qq_user_id: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
