import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector

from packages.persistence.config import DEFAULT_EMBEDDING_DIMENSION


class Base(DeclarativeBase):
    pass


class TimestampedModel:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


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
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    chat_session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    message_id: Mapped[str | None] = mapped_column(String(256), index=True)
    status: Mapped[str] = mapped_column(String(32), default="received", index=True)
    reply_content: Mapped[str | None] = mapped_column(Text)
    outbound_status: Mapped[str | None] = mapped_column(String(32), index=True)
    outbound_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outbound_error_code: Mapped[str | None] = mapped_column(String(64))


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
    source_runtime_mode: Mapped[str] = mapped_column(String(16))
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("memory_atoms.id"))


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
    __table_args__ = (UniqueConstraint("source_uri", "version", name="uq_knowledge_document_version"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    source_uri: Mapped[str] = mapped_column(String(1024), index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    content: Mapped[str] = mapped_column(Text)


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
    trace_id: Mapped[uuid.UUID] = mapped_column(index=True)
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


class TrainingRun(TimestampedModel, Base):
    __tablename__ = "training_runs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("training_jobs.id"))
    status: Mapped[str] = mapped_column(String(32))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)


class ModelVersion(TimestampedModel, Base):
    __tablename__ = "model_versions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    model_id: Mapped[str] = mapped_column(String(256), index=True)
    version: Mapped[str] = mapped_column(String(256))
    alias: Mapped[str | None] = mapped_column(String(32), index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class WorkerNode(TimestampedModel, Base):
    __tablename__ = "worker_nodes"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    worker_id: Mapped[str] = mapped_column(String(128), unique=True)
    node_name: Mapped[str] = mapped_column(String(256), unique=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="REGISTERING")
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gpu_name: Mapped[str | None] = mapped_column(String(256))
    gpu_count: Mapped[int | None] = mapped_column(Integer)
    vram_total_mb: Mapped[int | None] = mapped_column(Integer)
    vram_used_mb: Mapped[int | None] = mapped_column(Integer)
    vram_free_mb: Mapped[int | None] = mapped_column(Integer)
    loaded_model: Mapped[str | None] = mapped_column(String(256))
    model_version: Mapped[str | None] = mapped_column(String(256))
    model_alias: Mapped[str | None] = mapped_column(String(128))


class InferenceJob(TimestampedModel, Base):
    __tablename__ = "inference_jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(index=True)
    trace_id: Mapped[uuid.UUID] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    target_worker_id: Mapped[str] = mapped_column(String(128), index=True)
    model_alias: Mapped[str | None] = mapped_column(String(128))
    model_version_requirement: Mapped[str | None] = mapped_column(String(256))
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
