from __future__ import annotations

from hashlib import sha256
from typing import Any, Callable
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from packages.character_cards.service import CharacterCardService
from packages.chat.service import ChatService
from packages.fixed_qa.service import FixedQAService
from packages.graph_memory.service import GraphContextProvider, graph_memory_service
from packages.knowledge.service import KnowledgeService
from packages.persistence.models import DialogueDebugAuditEvent, DialogueDebugSession, DialogueProviderConfig, DialogueProviderProfile, DialogueSharedConfig, InteractionTrace, Message, SessionRecord, User
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.providers.router import ProviderRouter
from packages.schemas.chat import ChatRequest
from packages.schemas.dialogue_debug import DebugAuditRead, DebugSendRead, DebugSessionDetailRead, DebugSessionRead


class DialogueDebugError(ValueError):
    pass


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()[:12]


def maskSensitiveDebugFields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: maskSensitiveDebugFields(item) if key in {"content_hashes", "content_lengths"} else "[redacted]" if any(marker in key.lower() for marker in ("key", "secret", "token", "password", "authorization", "prompt", "content", "url")) else maskSensitiveDebugFields(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [maskSensitiveDebugFields(item) for item in value]
    return value


def redactDebugPayload(payload: dict[str, Any]) -> dict[str, Any]:
    return maskSensitiveDebugFields(payload)


def summarizeModelMessages(messages: list[dict[str, str]]) -> dict[str, object]:
    return {
        "message_count": len(messages),
        "roles": [item.get("role", "unknown") for item in messages],
        "content_hashes": [_digest(item.get("content", "")) for item in messages],
        "content_lengths": [len(item.get("content", "")) for item in messages],
    }


def summarizeContextBuilderInput(context: Any) -> dict[str, object]:
    return {
        "persona_version": context.persona_version,
        "recent_message_count": len(context.recent_messages),
        "memory_count": len(context.memories),
        "knowledge_chunk_count": len(context.knowledge_chunks),
        "behavior_example_count": len(context.behavior_examples),
        "runtime_mode": context.runtime_mode,
    }


class DialogueDebugService:
    def __init__(
        self,
        session: Session,
        router: ProviderRouter,
        knowledge_service: KnowledgeService | None,
        graph_context_provider: GraphContextProvider | None = None,
    ) -> None:
        self.session = session
        self.router = router
        self.knowledge_service = knowledge_service
        self.graph_context_provider = graph_context_provider or graph_memory_service

    def _audit(self, action: str, actor: User, debug: DialogueDebugSession | None, result: str, metadata: dict[str, object] | None = None) -> None:
        self.session.add(DialogueDebugAuditEvent(action=action, actor_user_id=actor.id, session_id=debug.session_id if debug else None, scope=debug.scope if debug else None, card_id=debug.card_id if debug else None, result=result, metadata_=redactDebugPayload(metadata or {})))

    def _owned(self, debug_id: str, actor: User) -> DialogueDebugSession:
        try:
            debug = self.session.get(DialogueDebugSession, UUID(debug_id))
        except ValueError as exc:
            raise DialogueDebugError("Debug session not found") from exc
        if debug is None or debug.owner_user_id != actor.id:
            raise DialogueDebugError("Debug session not found")
        return debug

    def _card(self, card_id: str | None) -> str | None:
        if card_id is None:
            return None
        try:
            return CharacterCardService(self.session).get(card_id).card_id
        except LookupError as exc:
            raise DialogueDebugError("Character card not found") from exc

    def create(self, actor: User, scope: str, card_id: str | None) -> DialogueDebugSession:
        card_id = self._card(card_id)
        session_id = f"debug-{uuid4()}"
        session_record = SessionRecord(id=session_id, channel="web", user_id=str(actor.id), owner_user_id=actor.id, channel_user_key=str(actor.id), title="Dialogue debug")
        self.session.add(session_record)
        self.session.flush()
        debug = DialogueDebugSession(session_id=session_id, owner_user_id=actor.id, scope=scope, card_id=card_id)
        self.session.add(debug)
        self._audit("create", actor, debug, "accepted", {"scope": scope, "card_selected": card_id is not None})
        self.session.commit()
        self.session.refresh(debug)
        return debug

    def list(self, actor: User) -> list[DialogueDebugSession]:
        return list(self.session.scalars(select(DialogueDebugSession).where(DialogueDebugSession.owner_user_id == actor.id).order_by(DialogueDebugSession.updated_at.desc())))

    def switch_card(self, debug_id: str, card_id: str | None, actor: User) -> DialogueDebugSession:
        debug = self._owned(debug_id, actor)
        debug.card_id = self._card(card_id)
        self._audit("switch_card", actor, debug, "accepted", {"card_selected": debug.card_id is not None})
        self.session.commit()
        return debug

    def clear(self, debug_id: str, actor: User) -> None:
        debug = self._owned(debug_id, actor)
        self.session.execute(delete(Message).where(Message.session_id == debug.session_id))
        self._audit("clear", actor, debug, "accepted")
        self.session.commit()

    def read(self, debug_id: str, actor: User) -> DebugSessionDetailRead:
        debug = self._owned(debug_id, actor)
        messages = list(self.session.scalars(select(Message).where(Message.session_id == debug.session_id).order_by(Message.created_at, Message.id)))
        audits = list(self.session.scalars(select(DialogueDebugAuditEvent).where(DialogueDebugAuditEvent.session_id == debug.session_id).order_by(DialogueDebugAuditEvent.created_at.desc()).limit(30)))
        return DebugSessionDetailRead(**self._read(debug).model_dump(), message_count=len(messages), message_summary=[{"role": item.role, "content_hash": _digest(item.content), "content_length": len(item.content)} for item in messages], audits=[DebugAuditRead(action=item.action, result=item.result, session_id=item.session_id, scope=item.scope, card_id=item.card_id, metadata=redactDebugPayload(item.metadata_), created_at=item.created_at) for item in audits])

    def _read(self, debug: DialogueDebugSession) -> DebugSessionRead:
        return DebugSessionRead(id=debug.id, session_id=debug.session_id, scope=debug.scope, card_id=debug.card_id, created_at=debug.created_at, updated_at=debug.updated_at)

    def _override_router(self, request_provider: str | None, model: str | None) -> ProviderRouter:
        if request_provider is None and model is None:
            return self.router
        if request_provider not in {None, "external-openai"} or not isinstance(self.router.external, ExternalOpenAIProvider) or self.router.mode != "cloud":
            raise DialogueDebugError("Provider/model override is unavailable for the active runtime")
        external = self.router.external
        if model is None or not model.strip():
            raise DialogueDebugError("A non-empty model override is required")
        configured_model = model.strip()
        shared = self.session.scalar(select(DialogueSharedConfig).limit(1))
        config = self.session.scalar(select(DialogueProviderConfig).join(DialogueProviderProfile).where(DialogueProviderProfile.id == shared.active_profile_id, DialogueProviderConfig.provider_id == "external-openai")) if shared and shared.active_profile_id else None
        allowed_models = set(config.model_catalog or []) | ({config.default_model} if config and config.default_model else set())
        if config is None or config.disabled or configured_model not in allowed_models:
            raise DialogueDebugError("Requested model override is not enabled for the active provider profile")
        return ProviderRouter(external=ExternalOpenAIProvider(base_url=external.base_url, api_key=external.api_key, model_id=configured_model, connect_timeout=external.timeout.connect, read_timeout=external.timeout.read, max_retries=external.max_retries, transport=external.transport, client=external._client, retry_base_delay=external.retry_base_delay), mode="cloud")

    async def send(self, debug_id: str, content: str, provider_override: str | None, model_override: str | None, raw_debug: bool, actor: User) -> DebugSendRead:
        debug = self._owned(debug_id, actor)
        fixed_qa = FixedQAService(self.session).match(debug.card_id, content)
        if fixed_qa.matched:
            assert fixed_qa.answer is not None
            self._audit("send", actor, debug, "accepted", {"response_source": "fixed_qa", "raw_debug": raw_debug})
            self.session.commit()
            return DebugSendRead(session_id=debug.session_id, trace_id=uuid4(), provider="fixed_qa", model_id=None, runtime_mode="fixed_qa", assistant_message=fixed_qa.answer, timing={}, debug_payload_available=raw_debug, debug_payload={"response_source": "fixed_qa"} if raw_debug else None, response_source="fixed_qa")
        try:
            graph_context = self.graph_context_provider.context(debug.card_id, content)
        except Exception:
            graph_context = None
        captured: dict[str, object] = {}
        def observe(context: Any, messages: list[dict[str, str]]) -> None:
            captured.update({"context": summarizeContextBuilderInput(context), "model_messages": summarizeModelMessages(messages)})
        result = await ChatService(self.session, self._override_router(provider_override, model_override), self.knowledge_service).chat(ChatRequest(channel="web", session_id=debug.session_id, user_id=str(actor.id), text=content), debug_observer=observe)
        trace = self.session.get(InteractionTrace, result.trace_id)
        payload = trace.payload if trace is not None else {}
        timing = payload.get("timing") if isinstance(payload.get("timing"), dict) else {}
        safe_timing = {key: value for key, value in timing.items() if isinstance(value, (int, float, type(None)))}
        debug_payload = redactDebugPayload(captured) if raw_debug else None
        self._audit("send", actor, debug, "accepted", {"trace_id": str(result.trace_id), "provider_override": provider_override is not None, "model_override": model_override is not None, "raw_debug": raw_debug})
        self.session.commit()
        return DebugSendRead(session_id=debug.session_id, trace_id=result.trace_id, provider=result.provider, model_id=payload.get("model_id") if isinstance(payload.get("model_id"), str) else None, runtime_mode=result.runtime_mode, assistant_message=result.response.speech, timing=safe_timing, debug_payload_available=raw_debug, debug_payload=debug_payload, response_source="provider", graph_memory_context=graph_context)