import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from packages.persistence.models import (
    Feedback,
    InteractionTrace,
    Message,
    PersonaVersion,
    R12ReviewCandidate,
    R12ReviewDecision,
    R12ReviewEvent,
    R12ReviewFeedback,
    R12ReviewMode,
    R12ReviewOutbox,
    R12PreferenceAnalysis,
    R12PreferenceScope,
    R12Reviewer,
    MemoryAtomRecord,
    SessionRecord,
    TrainingCandidate,
)
from packages.providers.base import ProviderResponseError
from packages.reviews.generation import CandidateDraft, ProviderRouterReviewCandidateGenerator
from packages.providers.router import RoutedProvider
from packages.reviews.service import (
    ReviewError,
    claim_outbox,
    decide_review,
    expire_review_events,
    generate_review_candidates,
    ingest_onebot_event,
    mark_outbox_result,
    retry_failed_outbox,
    set_review_mode,
)
from packages.reviews.preferences import (
    preference_instruction,
    preference_snapshot,
    rank_candidates,
    rollback_preference_scope,
)
from packages.schemas.chat import KnowledgeChunk
from packages.schemas.qq import OneBotEvent


class FixtureGenerator:
    def __init__(self, candidates: list[str]) -> None:
        self.candidates = candidates
        self.contexts: list[dict[str, object]] = []

    async def generate(self, context_snapshot, *, count: int, trace_id: str):
        assert count == 4
        assert trace_id
        self.contexts.append(context_snapshot)
        return [
            CandidateDraft(text, "fixture-model", {"candidate_index": index})
            for index, text in enumerate(self.candidates, start=1)
        ]


class TraceFixtureGenerator:
    async def generate(self, context_snapshot, *, count: int, trace_id: str):
        assert count == 4
        assert trace_id
        texts = [
            "第一条候选先用温和语气回应问题，并给出简短结论。",
            "第二条候选从具体事实出发，解释关键原因后收束。",
            "第三条候选用更活泼的表达承接对话，不引入额外假设。",
            "第四条候选直接给出行动建议，并明确尚不确定的信息。",
        ]
        return [
            CandidateDraft(
                texts[index - 1],
                "fixture-local:fixture-qwen",
                {"candidate_index": index},
                trace_id=uuid4(),
                provider_name="fixture-local",
                runtime_mode="local",
                duration_ms=index * 10,
            )
            for index in range(1, count + 1)
        ]


class BatchTraceFixtureGenerator:
    async def generate(self, context_snapshot, *, count: int, trace_id: str):
        assert count == 4
        assert trace_id
        trace_id = uuid4()
        results = [
            {"strategy": "direct", "speech": "直接给出明确答案。"},
            {"strategy": "warm", "speech": "用亲切自然的语气回应。"},
            {"strategy": "contextual", "speech": "引用上下文里的具体事实。"},
            {"strategy": "alternative", "speech": "换个完整句式作答。"},
        ]
        payload = {"status": "completed", "response_candidates": results}
        return [
            CandidateDraft(
                item["speech"],
                "fixture-local:fixture-qwen",
                {"candidate_index": index, "candidate_strategy": item["strategy"]},
                trace_id=trace_id,
                provider_name="fixture-local",
                runtime_mode="local",
                duration_ms=25,
                trace_payload=payload,
            )
            for index, item in enumerate(results, start=1)
        ]


class InvalidResponseRouter:
    def __init__(self) -> None:
        self.route = RoutedProvider(
            type("FixtureProvider", (), {"name": "fixture-local", "model_id": "fixture-qwen"})(),
            runtime_mode="local",
        )

    async def select(self):
        return self.route

    async def generate(self, messages, response_schema, trace_id, route=None):
        raise ProviderResponseError("fixture invalid structured response")


class FixtureKnowledgeService:
    def __init__(self, chunks: list[KnowledgeChunk], collection_id=None) -> None:
        self.chunks = chunks
        self.collection_id = collection_id

    async def asearch(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        assert query
        assert limit == 5
        return self.chunks


def _activate_persona(session) -> None:
    if session.scalar(
        select(PersonaVersion).where(
            PersonaVersion.persona_id == "inaba-1",
            PersonaVersion.version == "production-snapshot",
        )
    ) is None:
        session.add(
            PersonaVersion(
                id=uuid4(),
                persona_id="inaba-1",
                version="production-snapshot",
                display_name="Inaba",
                system_prompt="Use the active staging persona.",
                metadata_={},
                is_active=True,
            )
        )
        session.commit()


def _event(message_id: int = 101, content: str = "same text", message_type: str = "group") -> OneBotEvent:
    return OneBotEvent(
        post_type="message",
        self_id=10001,
        message_type=message_type,
        user_id=20002,
        group_id=30003 if message_type == "group" else None,
        message_id=message_id,
        message=content,
        raw_message=content,
        time=1734300000,
    )


def _review_mode(session, mode: str = "review") -> None:
    set_review_mode(
        session,
        scope_type="global",
        scope_id=None,
        mode=mode,
        passive_enabled=True,
        proactive_enabled=False,
        actor_user_id=None,
    )


def _create_review(session, message_id: int = 101) -> R12ReviewEvent:
    _activate_persona(session)
    _review_mode(session)
    event, action, error = ingest_onebot_event(session, "qqbot-staging", _event(message_id))
    assert action == "review"
    assert error is None
    assert event is not None
    return event


def test_dedupe_uses_onebot_identity_not_text_or_transport_session(session):
    _activate_persona(session)
    _review_mode(session)
    first, action, _ = ingest_onebot_event(session, "transport-a", _event(101, "same text"))
    retry, retry_action, _ = ingest_onebot_event(session, "transport-b", _event(101, "same text"))
    different_message, second_action, _ = ingest_onebot_event(
        session, "transport-b", _event(102, "same text")
    )

    assert action == "review"
    assert retry_action == "duplicate"
    assert retry.id == first.id
    assert second_action == "review"
    assert different_message.id != first.id
    assert session.query(R12ReviewEvent).count() == 2


def test_missing_message_id_is_not_deduped_by_text(session):
    _activate_persona(session)
    _review_mode(session)
    with pytest.raises(ReviewError, match="stable_onebot_identity_required"):
        ingest_onebot_event(session, "qqbot-staging", _event(message_id=None))


def test_four_distinct_candidates_and_reviewer_notification(session):
    event = _create_review(session)
    session.add(R12Reviewer(connection_identity="qqbot-staging", qq_user_id="reviewer-1"))
    session.commit()
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])

    candidates, error = asyncio.run(generate_review_candidates(session, event.id, generator))

    assert error is None
    assert len(candidates) == 4
    assert event.status == "review_pending"
    assert all(item.is_valid for item in candidates)
    assert len(generator.contexts) == 1
    assert generator.contexts[0]["messages"][0]["content"].startswith("Use the active staging persona.")
    assert "Follow safety policy" in generator.contexts[0]["messages"][0]["content"]
    notifications = session.scalars(
        select(R12ReviewOutbox).where(R12ReviewOutbox.review_event_id == event.id)
    ).all()
    assert len(notifications) == 1
    assert notifications[0].target_id == "reviewer-1"
    assert notifications[0].message_class == "system"


def test_generation_persists_per_candidate_model_trace(session):
    event = _create_review(session)

    candidates, error = asyncio.run(generate_review_candidates(session, event.id, TraceFixtureGenerator()))

    traces = session.scalars(
        select(InteractionTrace).where(
            InteractionTrace.event_id == event.id,
            InteractionTrace.payload["source"].as_string() == "r12_review_candidate_generation",
        )
    ).all()
    assert error is None
    assert len(candidates) == 4
    assert len(traces) == 4
    for candidate, trace in zip(candidates, traces, strict=True):
        assert trace.id == UUID(candidate.generation_parameters["trace_id"])
        assert trace.payload["provider"] == "fixture-local"
        assert trace.payload["model_version"] == "fixture-local:fixture-qwen"
        assert trace.payload["candidate_count"] == 1
        assert trace.payload["candidates"][0]["candidate_id"] == str(candidate.id)
        assert trace.payload["response_sha256"]
        assert trace.payload["request_messages_sha256"]


def test_generation_persists_one_batch_trace_with_original_outputs(session):
    event = _create_review(session)

    candidates, error = asyncio.run(
        generate_review_candidates(session, event.id, BatchTraceFixtureGenerator())
    )
    traces = session.scalars(
        select(InteractionTrace).where(
            InteractionTrace.event_id == event.id,
            InteractionTrace.payload["source"].as_string() == "r12_review_candidate_generation",
        )
    ).all()

    assert error is None
    assert len(candidates) == 4
    assert len(traces) == 1
    assert traces[0].payload["candidate_count"] == 4
    assert len(traces[0].payload["response_candidates"]) == 4
    assert traces[0].payload["response_candidates"][0]["speech"] == candidates[0].content


def test_invalid_model_response_records_attempt_and_releases_generation_lease(session):
    event = _create_review(session)
    generator = ProviderRouterReviewCandidateGenerator(InvalidResponseRouter())

    candidates, error = asyncio.run(generate_review_candidates(session, event.id, generator))

    session.refresh(event)
    trace = session.scalar(
        select(InteractionTrace).where(
            InteractionTrace.event_id == event.id,
            InteractionTrace.payload["source"].as_string() == "r12_review_candidate_generation",
        )
    )
    assert candidates == []
    assert error == "provider_invalid_response"
    assert event.status == "generation_failed"
    assert event.generation_lease_token is None
    assert trace is not None
    assert trace.payload["status"] == "failed"
    assert trace.payload["provider"] == "fixture-local"
    assert trace.payload["candidate_order"] is None
    assert trace.payload["request_messages_sha256"]


def test_review_context_uses_only_confirmed_identity_scoped_memory_and_public_knowledge(session):
    session_id = "qq:group:30003:user:20002"
    session.add(
        SessionRecord(
            id=session_id,
            channel="qq",
            user_id="synthetic-internal-user",
            channel_user_key="20002",
        )
    )
    matching_memory = MemoryAtomRecord(
        type="preference",
        subject_id="synthetic-internal-user",
        persona_id="inaba-1",
        session_id=session_id,
        content="合成记忆：喜欢薄荷茶。",
        scope="session",
        importance=0.8,
        confidence=0.9,
        confirmed=True,
        source_runtime_mode="human",
    )
    session.add_all(
        [
            matching_memory,
            MemoryAtomRecord(
                type="preference",
                subject_id="different-user",
                persona_id="inaba-1",
                session_id=session_id,
                content="不应读取的其他主体记忆。",
                scope="session",
                importance=0.9,
                confidence=0.9,
                confirmed=True,
                source_runtime_mode="human",
            ),
            MemoryAtomRecord(
                type="preference",
                subject_id="synthetic-internal-user",
                persona_id="inaba-1",
                session_id=session_id,
                content="不应读取的未确认记忆。",
                scope="session",
                importance=0.9,
                confidence=0.9,
                confirmed=False,
                source_runtime_mode="human",
            ),
        ]
    )
    session.commit()

    event = _create_review(session)
    chunk = KnowledgeChunk(
        id=uuid4(),
        document_id=uuid4(),
        content="合成知识证据：例子只用于本次回答。",
        score=0.91,
    )
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    candidates, error = asyncio.run(
        generate_review_candidates(
            session,
            event.id,
            generator,
            knowledge_service=FixtureKnowledgeService([chunk]),
        )
    )

    assert error is None
    assert len(candidates) == 4
    context = generator.contexts[0]
    system_prompt = context["messages"][0]["content"]
    assert "合成记忆：喜欢薄荷茶。" in system_prompt
    assert "其他主体记忆" not in system_prompt
    assert "未确认记忆" not in system_prompt
    assert "合成知识证据：例子只用于本次回答。" in system_prompt
    assert context["memory_refs"] == [
        {"id": str(matching_memory.id), "type": "preference", "scope": "session"}
    ]
    assert context["knowledge_retrieval"]["scope"] == "unbound_public"
    assert context["knowledge_retrieval"]["chunks"][0]["chunk_id"] == str(chunk.id)


def test_review_generation_refuses_private_knowledge_without_principal_mapping(session):
    event = _create_review(session)
    generator = FixtureGenerator(["one", "two", "three", "four"])
    candidates, error = asyncio.run(
        generate_review_candidates(
            session,
            event.id,
            generator,
            knowledge_service=FixtureKnowledgeService([], collection_id=uuid4()),
        )
    )

    assert candidates == []
    assert error == "knowledge_scope_unavailable"
    assert generator.contexts == []
    assert event.status == "generation_failed"


def test_review_context_ignores_history_and_memory_when_session_identity_mismatches(session):
    session_id = "qq:group:30003:user:20002"
    session.add(
        SessionRecord(
            id=session_id,
            channel="qq",
            user_id="different-internal-user",
            channel_user_key="99999",
        )
    )
    session.add(
        Message(
            session_id=session_id,
            role="assistant",
            content="不应读取的其他 QQ 主体历史。",
        )
    )
    session.commit()

    event = _create_review(session)
    messages = event.context_snapshot["messages"]
    assert all("其他 QQ 主体" not in item["content"] for item in messages)
    assert event.context_snapshot["memory_refs"] == []


def test_preference_effect_requires_two_feedback_and_can_be_rolled_back(session):
    _activate_persona(session)
    _review_mode(session)
    short_reply = "好呀！"
    detailed_reply = "首先，我来把这件事的背景、原因和几个可能的处理步骤都仔细说明一下。" * 3
    routine_candidates = [short_reply, "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"]

    first = _create_review(session, 101)
    asyncio.run(generate_review_candidates(session, first.id, FixtureGenerator(routine_candidates)))
    decide_review(
        session,
        event_id=first.id,
        decision_kind="candidate",
        candidate_order=1,
        final_text=None,
        send=False,
    )
    assert preference_snapshot(session, first)["signals"] == []

    second = _create_review(session, 102)
    asyncio.run(generate_review_candidates(session, second.id, FixtureGenerator(routine_candidates)))
    decide_review(
        session,
        event_id=second.id,
        decision_kind="candidate",
        candidate_order=1,
        final_text=None,
        send=False,
    )
    snapshot = preference_snapshot(session, second)
    assert any(item["key"] == "verbosity" and item["value"] == "concise" for item in snapshot["signals"])

    long_candidate = R12ReviewCandidate(
        review_event_id=second.id,
        generation=1,
        source_order=1,
        display_order=1,
        content=detailed_reply,
        is_valid=True,
    )
    concise_candidate = R12ReviewCandidate(
        review_event_id=second.id,
        generation=1,
        source_order=2,
        display_order=2,
        content=short_reply,
        is_valid=True,
    )
    ranked = rank_candidates([long_candidate, concise_candidate], snapshot)
    assert ranked[0].content == short_reply

    new_conversation = _create_review(session, 103)
    new_conversation.session_id = "synthetic-new-conversation-for-same-group-user"
    new_conversation_snapshot = preference_snapshot(session, new_conversation)
    assert any(
        item["key"] == "verbosity" and item["value"] == "concise"
        for item in new_conversation_snapshot["signals"]
    )

    scopes = list(session.query(R12PreferenceScope).all())
    assert scopes
    for scope in scopes:
        rollback_preference_scope(
            session,
            scope_type=scope.scope_type,
            scope_key=scope.scope_key,
            target_version=1,
            actor_user_id=None,
        )
    assert preference_snapshot(session, second)["signals"] == []


def test_conflicting_preference_feedback_does_not_activate_a_verbosity_rule(session):
    _activate_persona(session)
    _review_mode(session)
    concise = ["好呀！", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"]
    detailed = [
        "首先，我会把事情的背景、原因以及接下来可以采取的几个处理步骤都清楚地说明给你。" * 4,
        "我来帮你看看。",
        "稍等，我确认一下具体情况。",
        "好的，我马上处理。",
    ]

    for message_id, candidates, order in (
        (201, concise, 1),
        (202, detailed, 1),
    ):
        event = _create_review(session, message_id)
        asyncio.run(generate_review_candidates(session, event.id, FixtureGenerator(candidates)))
        decide_review(
            session,
            event_id=event.id,
            decision_kind="candidate",
            candidate_order=order,
            final_text=None,
            send=False,
        )

    snapshot = preference_snapshot(session, event)
    assert not any(item["key"] == "verbosity" for item in snapshot["signals"]), snapshot


def test_edited_and_rejected_feedback_are_captured_with_confirmation_threshold(session):
    _activate_persona(session)
    _review_mode(session)
    event = _create_review(session, 301)
    candidates = [
        "请随时告诉我。",
        "我来帮你看看。",
        "稍等，我确认一下具体情况。",
        "好的，我马上处理。",
    ]
    asyncio.run(generate_review_candidates(session, event.id, FixtureGenerator(candidates)))
    decision, _ = decide_review(
        session,
        event_id=event.id,
        decision_kind="edited",
        candidate_order=1,
        final_text="可以。",
        send=False,
    )
    feedback = session.query(R12ReviewFeedback).filter_by(review_event_id=event.id).one()
    analysis = session.scalar(
        select(R12PreferenceAnalysis).where(R12PreferenceAnalysis.review_feedback_id == feedback.id)
    )
    assert analysis is not None
    edit_signals = analysis.analysis["signals"]
    assert any(
        item["key"] == "closing" and item["value"] == "avoid_customer_service"
        and item["evidence_type"] == "explicit_edit"
        for item in edit_signals
    )
    assert preference_snapshot(session, event)["signals"] == []

    for message_id in (302, 303):
        rejected = _create_review(session, message_id)
        asyncio.run(generate_review_candidates(session, rejected.id, FixtureGenerator(candidates)))
        decide_review(
            session,
            event_id=rejected.id,
            decision_kind="not_send",
            candidate_order=None,
            final_text=None,
            send=False,
        )

    rejection_snapshot = preference_snapshot(session, rejected)
    assert any(
        item["key"] == "candidate_set" and item["value"] == "rejected_all"
        for item in rejection_snapshot["signals"]
    )
    assert "上一轮候选均被拒绝" in preference_instruction(rejection_snapshot)


def test_candidate_shortfall_and_duplicates_do_not_get_filled(session):
    event = _create_review(session)
    generator = FixtureGenerator(["重复回复", "重复回复", "第三个独立文本"])

    candidates, error = asyncio.run(generate_review_candidates(session, event.id, generator))

    assert error == "four_distinct_candidates_required"
    assert len(candidates) == 3
    assert event.status == "generation_failed"
    assert [item.is_valid for item in candidates] == [True, False, True]


def test_active_generation_lease_prevents_duplicate_generation(session):
    event = _create_review(session)
    event.status = "generating"
    event.generation_lease_token = "active-generation"
    event.generation_lease_expires_at = datetime.now(UTC) + timedelta(minutes=1)
    session.commit()
    generator = FixtureGenerator(["one", "two", "three", "four"])

    candidates, error = asyncio.run(generate_review_candidates(session, event.id, generator))

    assert candidates == []
    assert error == "generation_in_progress"
    assert generator.contexts == []
    assert event.generation_lease_token == "active-generation"


def test_expired_generation_lease_can_be_recovered(session):
    event = _create_review(session)
    event.status = "generating"
    event.generation_lease_token = "stale-generation"
    event.generation_lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    generator = FixtureGenerator(["one", "two", "three", "four"])

    candidates, error = asyncio.run(generate_review_candidates(session, event.id, generator))

    assert error is None
    assert len(candidates) == 4
    assert event.status == "review_pending"
    assert event.generation_lease_token is None
    assert event.generation_lease_expires_at is None


def test_decision_is_idempotent_and_outbox_unknown_is_never_reclaimed(session):
    event = _create_review(session)
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))

    decision, created = decide_review(
        session,
        event_id=event.id,
        decision_kind="candidate",
        candidate_order=2,
        final_text=None,
        send=True,
        reviewer_qq_user_id="reviewer-1",
    )
    duplicate, created_again = decide_review(
        session,
        event_id=event.id,
        decision_kind="candidate",
        candidate_order=2,
        final_text=None,
        send=True,
        reviewer_qq_user_id="reviewer-1",
    )

    assert created is True
    assert created_again is False
    assert duplicate.id == decision.id
    assert session.query(R12ReviewDecision).count() == 1
    assert session.query(R12ReviewFeedback).count() == 1
    assert session.query(R12ReviewOutbox).filter_by(decision_id=decision.id).count() == 1
    r12_feedback = session.query(R12ReviewFeedback).filter_by(review_event_id=event.id).one()
    assert r12_feedback.trace_id is not None
    assert session.get(InteractionTrace, r12_feedback.trace_id).payload["source"] == "r12_review"
    assert session.query(Feedback).filter_by(trace_id=r12_feedback.trace_id).one()
    candidate = session.query(TrainingCandidate).filter_by(trace_id=r12_feedback.trace_id).one()
    assert candidate.approved is False

    rows = claim_outbox(session, connection_identity="qqbot-staging", limit=10)
    send_row = next(row for row in rows if row.decision_id == decision.id)
    mark_outbox_result(
        session,
        outbox_id=send_row.id,
        connection_identity="qqbot-staging",
        outcome="unknown",
        error_code="timeout",
        message_id=None,
    )
    assert claim_outbox(session, connection_identity="qqbot-staging", limit=10) == []
    assert session.get(R12ReviewOutbox, send_row.id).status == "unknown"
    assert session.get(R12ReviewFeedback, r12_feedback.id).message_sent is False


def test_human_not_send_decision_records_review_without_creating_outbox(session):
    event = _create_review(session)
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))

    decision, created = decide_review(
        session,
        event_id=event.id,
        decision_kind="not_send",
        candidate_order=None,
        final_text=None,
        send=False,
        reviewer_qq_user_id="reviewer-1",
    )

    assert created is True
    assert decision.decision_kind == "not_send"
    assert decision.send_requested is False
    assert event.status == "decided"
    assert session.query(R12ReviewOutbox).filter_by(review_event_id=event.id).count() == 0


def test_sent_outbox_updates_r10_compatible_review_feedback(session):
    event = _create_review(session)
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))
    decide_review(
        session,
        event_id=event.id,
        decision_kind="candidate",
        candidate_order=1,
        final_text=None,
        send=True,
    )
    feedback = session.query(R12ReviewFeedback).filter_by(review_event_id=event.id).one()
    outbox = claim_outbox(session, connection_identity="qqbot-staging", limit=10)[0]

    mark_outbox_result(
        session,
        outbox_id=outbox.id,
        connection_identity="qqbot-staging",
        outcome="sent",
        error_code=None,
        message_id="onebot-synthetic-1",
    )

    trace = session.get(InteractionTrace, feedback.trace_id)
    conventional_feedback = session.query(Feedback).filter_by(trace_id=feedback.trace_id).one()
    assert feedback.message_sent is True
    assert outbox.external_message_id == "onebot-synthetic-1"
    assert trace.payload["message_sent"] is True
    assert conventional_feedback.corrected_response["message_sent"] is True


def test_failed_outbox_retry_reuses_idempotency_row_and_unknown_is_not_retried(session):
    event = _create_review(session)
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))
    decide_review(
        session,
        event_id=event.id,
        decision_kind="candidate",
        candidate_order=1,
        final_text=None,
        send=True,
    )
    outbox = claim_outbox(session, connection_identity="qqbot-staging", limit=10)[0]
    original_key = outbox.idempotency_key
    mark_outbox_result(
        session,
        outbox_id=outbox.id,
        connection_identity="qqbot-staging",
        outcome="failed",
        error_code="synthetic_rejection",
        message_id=None,
    )

    retried = retry_failed_outbox(session, outbox_id=outbox.id)
    assert retried.id == outbox.id
    assert retried.idempotency_key == original_key
    claimed_again = claim_outbox(session, connection_identity="qqbot-staging", limit=10)
    assert len(claimed_again) == 1
    assert claimed_again[0].id == outbox.id
    assert claimed_again[0].attempt_count == 2
    mark_outbox_result(
        session,
        outbox_id=outbox.id,
        connection_identity="qqbot-staging",
        outcome="unknown",
        error_code="synthetic_timeout",
        message_id=None,
    )
    with pytest.raises(ReviewError, match="outbox_retry_not_safe"):
        retry_failed_outbox(session, outbox_id=outbox.id)
    assert claim_outbox(session, connection_identity="qqbot-staging", limit=10) == []


def test_sent_result_requires_stable_message_id_and_conflicts_are_rejected(session):
    event = _create_review(session)
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))
    decide_review(
        session,
        event_id=event.id,
        decision_kind="candidate",
        candidate_order=1,
        final_text=None,
        send=True,
    )
    outbox = claim_outbox(session, connection_identity="qqbot-staging", limit=10)[0]
    with pytest.raises(ReviewError, match="outbox_message_id_required"):
        mark_outbox_result(
            session,
            outbox_id=outbox.id,
            connection_identity="qqbot-staging",
            outcome="sent",
            error_code=None,
            message_id=None,
        )
    mark_outbox_result(
        session,
        outbox_id=outbox.id,
        connection_identity="qqbot-staging",
        outcome="sent",
        error_code=None,
        message_id="onebot-synthetic-2",
    )
    with pytest.raises(ReviewError, match="outbox_result_conflict"):
        mark_outbox_result(
            session,
            outbox_id=outbox.id,
            connection_identity="qqbot-staging",
            outcome="sent",
            error_code=None,
            message_id="different-message-id",
        )


def test_training_only_never_creates_a_send_outbox(session):
    _activate_persona(session)
    _review_mode(session, mode="training_only")
    event, _, _ = ingest_onebot_event(session, "qqbot-staging", _event())
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))

    with pytest.raises(ReviewError, match="training_only_cannot_send"):
        decide_review(
            session,
            event_id=event.id,
            decision_kind="candidate",
            candidate_order=1,
            final_text=None,
            send=True,
        )
    decision, _ = decide_review(
        session,
        event_id=event.id,
        decision_kind="training_only",
        candidate_order=None,
        final_text=None,
        send=False,
    )
    assert decision.send_requested is False
    assert session.query(R12ReviewOutbox).filter_by(decision_id=decision.id).count() == 0


def test_expired_review_cancels_pending_notifications(session):
    event = _create_review(session)
    generator = FixtureGenerator(["可以的。", "我来帮你看看。", "稍等，我确认一下具体情况。", "好的，我马上处理。"])
    asyncio.run(generate_review_candidates(session, event.id, generator))
    event.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    assert expire_review_events(session) == 1
    assert event.status == "expired"
    assert all(
        row.status == "cancelled"
        for row in session.scalars(
            select(R12ReviewOutbox).where(R12ReviewOutbox.review_event_id == event.id)
        )
    )


def test_expire_review_events_can_be_scoped_by_connection(session):
    _activate_persona(session)
    _review_mode(session)
    first, first_action, _ = ingest_onebot_event(
        session,
        "transport-a",
        _event(301, "temporary A"),
    )
    second, second_action, _ = ingest_onebot_event(
        session,
        "transport-b",
        _event(302, "temporary B"),
    )
    assert first_action == "review"
    assert second_action == "review"

    now = datetime.now(UTC)
    first.expires_at = now - timedelta(seconds=1)
    second.expires_at = now - timedelta(seconds=1)
    session.commit()

    assert expire_review_events(session, connection_identity="transport-a") == 1
    session.refresh(first)
    session.refresh(second)
    assert first.status == "expired"
    assert second.status == "pending"
