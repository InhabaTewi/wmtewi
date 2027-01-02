from asyncio import timeout
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import logging
from time import perf_counter
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from packages.context_builder.builder import ContextBuilder
from packages.inference_jobs.service import EXACT_ONLY_JOB_TYPE, R12C10_TEST_MODE, InferenceJobService
from packages.knowledge.service import KnowledgeService
from packages.memory.service import (
    MemoryNotFoundError, MemoryService, personal_memory_session, personal_recall_requested,
)
from packages.memory.work_queue import enqueue
from packages.persistence.config import settings
from packages.persistence.models import InteractionTrace, Message, R12C13RequestExecution, SessionRecord
from packages.providers.base import ProviderError
from packages.providers.pool_chat import ChatModeRouter
from packages.providers.managed_chat import ManagedChatRouter
from packages.providers.model_ledger import ModelRoutingError, generation_cancelled, lock_chat_session
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse, ChatEvent, ChatRequest, ChatResult, KnowledgeSource
from packages.schemas.inference import InferenceJobPayload

logger = logging.getLogger(__name__)


class ChatService:
    def __init__(
        self,
        session: Session,
        router: ProviderRouter,
        knowledge_service: KnowledgeService | None = None,
    ) -> None:
        self.session = session
        self.router = router
        self.knowledge_service = knowledge_service

    @staticmethod
    def queue_r12c13(
        session: Session, request: ChatRequest, *, request_id: UUID, trace_id: UUID,
        worker_id: str, model_alias: str, model_source: str, model_version: str, ttl_seconds: int,
    ) -> UUID:
        event = ChatEvent(
            event_id=uuid4(), trace_id=trace_id, channel=request.channel,
            session_id=request.session_id, user_id=request.user_id, text=request.text,
            timestamp=datetime.now(UTC), metadata=request.metadata,
        )
        context = ContextBuilder(session).build(event, "local", request.persona_id, request.card_id)
        messages = ContextBuilder.to_messages(context, event)
        session.add_all([
            SessionRecord(id=event.session_id, channel=event.channel, user_id=event.user_id),
            InteractionTrace(
                id=trace_id, event_id=event.event_id,
                payload={
                    "trace_id": str(trace_id), "event_id": str(event.event_id),
                    "request_id": str(request_id), "session_id": event.session_id,
                    "persona_version": context.persona_version,
                    "runtime_mode": "local", "provider": "local-worker", "status": "QUEUED",
                    "memory_ids": [str(item.id) for item in context.memories],
                    "knowledge_chunk_ids": [], "behavior_example_ids": [],
                },
            ),
        ])
        session.flush()
        session.add(Message(session_id=event.session_id, role="user", content=event.text, trace_id=trace_id))
        job = InferenceJobService(session, ttl_seconds=ttl_seconds).create(
            request_id=request_id, trace_id=trace_id, target_worker_id=worker_id,
            payload=InferenceJobPayload(
                messages=messages,
                response_schema={"name": AgentResponse.__name__, "schema": AgentResponse.model_json_schema()},
                job_type=EXACT_ONLY_JOB_TYPE, evaluation_mode=R12C10_TEST_MODE, requested_model=model_source,
            ),
            model_alias=model_alias, model_version_requirement=model_version,
        )
        session.add(R12C13RequestExecution(request_id=request_id, trace_id=trace_id, job_id=job.id))
        session.flush()
        return job.id

    async def chat(
        self, request: ChatRequest,
        debug_observer: Callable[[object, list[dict[str, str]]], None] | None = None,
        *, memory_owner: UUID | None = None, enable_personal_memory: bool = True,
        allow_knowledge_embedding: bool = True,
    ) -> ChatResult:
        chat_started = perf_counter()
        trace_id = request.generation_id or uuid4()
        event = ChatEvent(
            event_id=uuid4(),
            trace_id=trace_id,
            channel=request.channel,
            session_id=request.session_id,
            user_id=request.user_id,
            text=request.text,
            timestamp=datetime.now(UTC),
            metadata=request.metadata,
        )
        record = self.session.get(SessionRecord, event.session_id)
        if record is not None and (
            record.user_id != event.user_id or record.channel != event.channel
            or (record.channel == "web" and record.owner_user_id is not None and record.owner_user_id != memory_owner)
        ):
            raise LookupError("Session not found")
        if memory_owner is not None and not (
            personal_memory_session(record) and record is not None and record.owner_user_id == memory_owner
            and record.channel == event.channel and event.user_id == str(memory_owner)
        ):
            raise LookupError("Session not found")
        selection_started = perf_counter()
        route = await self.router.select()
        private_memory_enabled = memory_owner is not None and enable_personal_memory
        managed = self.router if isinstance(self.router, ManagedChatRouter) else None
        scoped_external = managed is not None and managed.options.mode == "EXTERNAL_ONLY"
        private_context_allowed = private_memory_enabled and (
            self.router.mode == "local_worker" or (scoped_external and "memory" in managed.scopes)
        )
        external_history_only = private_memory_enabled and not private_context_allowed and not scoped_external
        timing_metadata: dict[str, int | None] = {
            "local_worker_selection_ms": round((perf_counter() - selection_started) * 1000),
            "memory_retrieval_ms": None,
        }
        knowledge_started = perf_counter()
        knowledge_chunks = []
        query_embedding: tuple[str, list[float]] | None = None
        memory_service = MemoryService(self.session)
        retrieve_knowledge = not external_history_only and (
            not scoped_external or "knowledge" in managed.scopes
        )
        if self.knowledge_service is not None and (retrieve_knowledge or private_context_allowed):
            has_documents = retrieve_knowledge and self.knowledge_service.repository.has_active_documents()
            model = self.knowledge_service.embedding_provider.model_id
            want_vectors = has_documents or (
                allow_knowledge_embedding and private_context_allowed and personal_recall_requested(event.text)
                and memory_service.repository.has_personal_embedding(event.user_id, request.persona_id, model)
            )
            try:
                if allow_knowledge_embedding and want_vectors:
                    embedding_started = perf_counter()
                    if memory_owner is None:
                        vector = await self.knowledge_service.embed_query(event.text)
                    else:
                        async with timeout(settings.personal_gte_chat_timeout_seconds):
                            vector = await self.knowledge_service.embed_query(event.text)
                    timing_metadata["embedding_ms"] = round((perf_counter() - embedding_started) * 1000)
                    query_embedding = model, vector
                    if has_documents:
                        knowledge_chunks = self.knowledge_service.search_with_vector(event.text, vector)
                elif has_documents:
                    timing_metadata["knowledge_keyword_only"] = 1
                    knowledge_chunks = self.knowledge_service.keyword_search(event.text)
            except (ProviderError, TimeoutError) as exc:
                if memory_owner is None:
                    raise
                logger.warning("Chat retrieval unavailable trace=%s kind=%s", trace_id, type(exc).__name__)
                timing_metadata["knowledge_unavailable"] = 1
                if has_documents:
                    knowledge_chunks = self.knowledge_service.keyword_search(event.text)
        timing_metadata["knowledge_retrieval_ms"] = round((perf_counter() - knowledge_started) * 1000)
        context_started = perf_counter()
        builder = (
            ContextBuilder(self.session, context_window=settings.web_local_context_tokens)
            if private_context_allowed else ContextBuilder(self.session)
        )
        context = builder.build(
            event,
            route.runtime_mode,
            request.persona_id,
            request.card_id,
            knowledge_chunks,
            allow_personal=private_context_allowed,
            external_history_only=external_history_only,
            memory_query_embedding=query_embedding,
        )
        timing_metadata["context_build_ms"] = round((perf_counter() - context_started) * 1000)
        timing_metadata["memory_retrieval_ms"] = context.memory_retrieval_ms
        timing_metadata["knowledge_retrieved_count"] = len(knowledge_chunks)
        timing_metadata["knowledge_injected_count"] = len(context.knowledge_chunks)
        timing_metadata["memory_injected_count"] = len(context.memories)
        started_at = perf_counter()
        model_messages = ContextBuilder.to_messages(context, event)
        if debug_observer is not None:
            debug_observer(context, model_messages)
        no_evidence = request.require_knowledge_sources and not context.knowledge_chunks
        try:
            if no_evidence:
                response = AgentResponse(speech="未找到足以回答该问题的可核验资料。")
                timing_metadata["grounded_no_evidence"] = 1
            elif managed is not None:
                response, route = await managed.generate_scoped(
                    context, model_messages, trace_id, route, messages_fit=builder.messages_fit,
                )
            else:
                provider_options = {"current_user_text": event.text} if isinstance(self.router, ChatModeRouter) else {}
                response, route = await self.router.generate(
                    model_messages, AgentResponse, str(trace_id), route, session_id=request.session_id, **provider_options,
                )
        except ProviderError as exc:
            trace_metadata = getattr(exc, "failover_trace_metadata", None)
            if trace_metadata is not None:
                timing_metadata.update(trace_metadata)
                timing_metadata["total_chat_ms"] = round((perf_counter() - chat_started) * 1000)
                self._persist_failure_trace(event, context, trace_metadata, request.persona_id, timing_metadata)
                self.session.commit()
            raise
        latency_ms = round((perf_counter() - started_at) * 1000)
        timing_metadata.update(route.trace_metadata or {})
        timing_metadata.setdefault("total_provider_ms", latency_ms)
        timing_metadata["total_chat_ms"] = round((perf_counter() - chat_started) * 1000)
        if managed is not None:
            timing_metadata["model_mode"] = managed.options.mode
        if no_evidence:
            timing_metadata["memory_injected_count"] = 0
            timing_metadata["knowledge_injected_count"] = 0
        elif scoped_external:
            timing_metadata["memory_injected_count"] = len(context.memories) if "memory" in managed.scopes else 0
        if managed is not None:
            lock_chat_session(self.session, event.session_id, managed.owner)
            if generation_cancelled(self.session, trace_id, event.session_id):
                raise ModelRoutingError("cancelled", "生成已取消", 409)
        sources = [
            KnowledgeSource(
                id=chunk.id, document_id=chunk.document_id, source_uri=chunk.source_uri,
                document_version=chunk.document_version, ordinal=chunk.ordinal,
            )
            for chunk in context.knowledge_chunks
        ]
        provider_name = "core-grounding" if no_evidence else route.provider.name
        user_message = self._persist(
            event, context, response, route, latency_ms, timing_metadata, sources,
            provider_name, None if no_evidence else route.provider.model_id,
        )
        write_memory = memory_owner is not None and enable_personal_memory and not no_evidence
        if write_memory and settings.personal_background_work_enabled and memory_owner is not None:
            try:
                with self.session.begin_nested():
                    memory_service.lock_owner(memory_owner)
                    if memory_service.policy(memory_owner) != "off":
                        enqueue(self.session, memory_owner, "extract", user_message.id, {
                            "persona": request.persona_id, "event": str(event.event_id),
                            "runtime": route.runtime_mode, "local": private_context_allowed and route.runtime_mode == "local",
                            "embed": private_context_allowed and allow_knowledge_embedding,
                        })
                        if private_context_allowed and route.runtime_mode == "local":
                            enqueue(self.session, memory_owner, "summary", user_message.id, {})
            except (MemoryNotFoundError, SQLAlchemyError) as exc:
                logger.error("Personal work enqueue failed trace=%s kind=%s", trace_id, type(exc).__name__)
        self.session.commit()
        if (
            write_memory and memory_owner is not None and not settings.personal_background_work_enabled
            and isinstance(response, AgentResponse)
        ):
            try:
                memory = memory_service.extract_personal(
                    owner=memory_owner, persona_id=request.persona_id, session_id=event.session_id,
                    source_message_id=user_message.id, source_event_id=event.event_id, text=event.text,
                    proposals=response.memory_candidates, runtime_mode=route.runtime_mode,
                )
                self.session.commit()
            except (MemoryNotFoundError, SQLAlchemyError) as exc:
                self.session.rollback()
                logger.warning("Personal memory write failed trace=%s kind=%s", trace_id, type(exc).__name__)
            else:
                if (
                    memory is not None and private_context_allowed and allow_knowledge_embedding
                    and self.knowledge_service is not None
                ):
                    await memory_service.index_personal(memory_owner, memory, self.knowledge_service.embedding_provider)
        return ChatResult(
            trace_id=trace_id,
            runtime_mode=route.runtime_mode,
            provider=provider_name,
            response=response,
            knowledge_sources=sources,
        )

    def _persist(
        self,
        event,
        context,
        response,
        route,
        latency_ms: int,
        timing_metadata: dict[str, object],
        knowledge_sources: list[KnowledgeSource],
        provider_name: str,
        model_id: str | None,
    ) -> Message:
        session_record = self.session.get(SessionRecord, event.session_id)
        if session_record is None:
            session_record = SessionRecord(
                id=event.session_id,
                channel=event.channel,
                user_id=event.user_id,
            )
            self.session.add(session_record)
            self.session.flush()
        user_created_at = datetime.now(UTC)
        assistant_created_at = user_created_at + timedelta(microseconds=1)
        user_message = Message(
            session_id=event.session_id, role="user", content=event.text, trace_id=event.trace_id,
            created_at=user_created_at, updated_at=user_created_at,
        )
        self.session.add_all(
            [
                user_message,
                Message(
                    session_id=event.session_id,
                    role="assistant",
                    content=response.speech,
                    trace_id=event.trace_id,
                    created_at=assistant_created_at,
                    updated_at=assistant_created_at,
                ),
            ]
        )
        self.session.add(
            InteractionTrace(
                id=event.trace_id,
                event_id=event.event_id,
                payload={
                    "trace_id": str(event.trace_id),
                    "event_id": str(event.event_id),
                    "persona_version": context.persona_version,
                    "memory_ids": [str(memory.id) for memory in context.memories],
                    "knowledge_chunk_ids": [str(chunk.id) for chunk in context.knowledge_chunks],
                    "knowledge_sources": [source.model_dump(mode="json") for source in knowledge_sources],
                    "summary_source_message_ids": [str(entry.source_message_id) for entry in context.session_summary],
                    "behavior_example_ids": [str(example.id) for example in context.behavior_examples],
                    "runtime_mode": route.runtime_mode,
                    "provider": provider_name,
                    "model_id": model_id,
                    "response": response.model_dump(mode="json", exclude={"memory_candidates"}),
                    "latency_ms": latency_ms,
                    **(route.trace_metadata or {}),
                    "timing": timing_metadata,
                },
            )
        )
        return user_message

    def _persist_failure_trace(
        self,
        event,
        context,
        trace_metadata: dict[str, object],
        persona_id: str,
        timing_metadata: dict[str, object],
    ) -> None:
        self.session.add(
            InteractionTrace(
                id=event.trace_id,
                event_id=event.event_id,
                payload={
                    "trace_id": str(event.trace_id),
                    "event_id": str(event.event_id),
                    "persona_version": context.persona_version,
                    "runtime_mode": "api",
                    "provider": trace_metadata["final_provider"],
                    "persona_id": persona_id,
                    **trace_metadata,
                    "timing": timing_metadata,
                },
            )
        )