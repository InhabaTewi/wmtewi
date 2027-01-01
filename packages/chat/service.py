from collections.abc import Callable
from datetime import UTC, datetime
from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from packages.context_builder.builder import ContextBuilder
from packages.inference_jobs.service import EXACT_ONLY_JOB_TYPE, R12C10_TEST_MODE, InferenceJobService
from packages.knowledge.service import KnowledgeService
from packages.memory.service import MemoryService
from packages.persistence.models import InteractionTrace, Message, R12C13RequestExecution, SessionRecord
from packages.providers.base import ProviderError
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse, ChatEvent, ChatRequest, ChatResult
from packages.schemas.inference import InferenceJobPayload
from packages.schemas.memory import MemoryCandidateCreate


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

    async def chat(self, request: ChatRequest, debug_observer: Callable[[object, list[dict[str, str]]], None] | None = None) -> ChatResult:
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
        selection_started = perf_counter()
        route = await self.router.select()
        timing_metadata: dict[str, int | None] = {
            "local_worker_selection_ms": round((perf_counter() - selection_started) * 1000),
            "memory_retrieval_ms": None,
        }
        knowledge_started = perf_counter()
        knowledge_chunks = await self.knowledge_service.asearch(event.text) if self.knowledge_service else []
        timing_metadata["knowledge_retrieval_ms"] = round((perf_counter() - knowledge_started) * 1000)
        context_started = perf_counter()
        context = ContextBuilder(self.session).build(
            event,
            route.runtime_mode,
            request.persona_id,
            request.card_id,
            knowledge_chunks,
        )
        timing_metadata["context_build_ms"] = round((perf_counter() - context_started) * 1000)
        started_at = perf_counter()
        model_messages = ContextBuilder.to_messages(context, event)
        if debug_observer is not None:
            debug_observer(context, model_messages)
        try:
            response, route = await self.router.generate(
                model_messages, AgentResponse, str(trace_id), route, session_id=request.session_id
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
        self._persist(event, context, response, route, latency_ms, request.persona_id, timing_metadata)
        self.session.commit()
        return ChatResult(
            trace_id=trace_id,
            runtime_mode=route.runtime_mode,
            provider=route.provider.name,
            response=response,
        )

    def _persist(
        self,
        event,
        context,
        response,
        route,
        latency_ms: int,
        persona_id: str,
        timing_metadata: dict[str, object],
    ) -> None:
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
        self.session.add_all(
            [
                Message(
                    session_id=event.session_id,
                    role="user",
                    content=event.text,
                    trace_id=event.trace_id,
                    created_at=user_created_at,
                    updated_at=user_created_at,
                ),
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
        memory_service = MemoryService(self.session)
        for candidate in response.memory_candidates:
            memory_service.create_candidate(
                MemoryCandidateCreate(
                    **(
                        candidate.model_dump()
                        | {
                            "source_event_id": event.event_id,
                            "source_runtime_mode": route.runtime_mode,
                            "persona_id": persona_id,
                            "subject_id": event.user_id,
                            "session_id": event.session_id,
                        }
                    ),
                )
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
                    "behavior_example_ids": [str(example.id) for example in context.behavior_examples],
                    "runtime_mode": route.runtime_mode,
                    "provider": route.provider.name,
                    "model_id": route.provider.model_id,
                    "response": response.model_dump(mode="json"),
                    "latency_ms": latency_ms,
                    **(route.trace_metadata or {}),
                    "timing": timing_metadata,
                },
            )
        )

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