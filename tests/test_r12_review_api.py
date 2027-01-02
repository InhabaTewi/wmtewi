import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest

from apps.control_api import dependencies
from apps.control_api.main import app
from apps.control_api.reviews import get_review_candidate_generator
from packages.persistence.models import (
    PersonaVersion,
    R12PreferenceConfig,
    R12ReviewCandidate,
    R12ReviewDecision,
    R12ReviewEvent,
    R12ReviewMessageRef,
    R12Reviewer,
    R12TrainingDataset,
    R12TrainingSample,
    TrainingJob,
    User,
)
from packages.reviews.generation import CandidateDraft
from packages.reviews.service import set_review_mode


class FixtureGenerator:
    def __init__(self) -> None:
        self.calls = 0
        self.contexts = []

    async def generate(self, context_snapshot, *, count: int, trace_id: str):
        self.calls += 1
        self.contexts.append(context_snapshot)
        assert count == 4
        assert trace_id
        return [
            CandidateDraft(text, "fixture-model", {"candidate_index": index})
            for index, text in enumerate(["可以的。", "我来帮你看看。", "稍等，我确认一下。", "好的，我马上处理。"], 1)
        ]


class FixtureKnowledgeService:
    collection_id = None

    def __init__(self) -> None:
        self.calls = 0
        self.chunk = SimpleNamespace(
            id=uuid4(),
            document_id=uuid4(),
            score=0.94,
            content="合成知识证据：隔离测试答案。",
        )

    async def asearch(self, _query: str, *, limit: int):
        self.calls += 1
        assert limit == 5
        return [self.chunk]


@pytest.fixture
def admin(session) -> User:
    user = User(
        display_name="R12 Review Test Admin",
        username="r12-review-test-admin",
        auth_type="dev",
        is_active=True,
        is_admin=True,
        role="admin",
    )
    session.add(user)
    session.commit()
    return user


def _event(message_id: int = 501, message_type: str = "group") -> dict:
    return {
        "post_type": "message",
        "self_id": 10001,
        "message_type": message_type,
        "user_id": 20002,
        "group_id": 30003 if message_type == "group" else None,
        "message_id": message_id,
        "message": "请帮忙处理这个事情",
        "raw_message": "请帮忙处理这个事情",
        "time": 1734300000,
    }


def _setup_review(session, mode: str = "review") -> None:
    session.add(
        PersonaVersion(
            id=uuid4(),
            persona_id="inaba-1",
            version="test",
            display_name="Inaba",
            system_prompt="staging Persona",
            metadata_={},
            is_active=True,
        )
    )
    session.add(R12Reviewer(connection_identity="qqbot-staging", qq_user_id="reviewer-1"))
    session.flush()
    set_review_mode(
        session,
        scope_type="global",
        scope_id=None,
        mode=mode,
        passive_enabled=True,
        proactive_enabled=False,
        actor_user_id=None,
    )


def _client(
    session,
    monkeypatch,
    *,
    admin: User | None = None,
    generator=None,
    knowledge_service=None,
    channel_auth=True,
):
    def override_session():
        yield session

    monkeypatch.setitem(app.dependency_overrides, dependencies.get_session, override_session)
    monkeypatch.setitem(
        app.dependency_overrides,
        dependencies.get_knowledge_service,
        lambda: knowledge_service,
    )
    if channel_auth:
        monkeypatch.setitem(app.dependency_overrides, dependencies.require_qq_channel_authorization, lambda: None)
        monkeypatch.setitem(app.dependency_overrides, dependencies.require_qq_onebot_event_authorization, lambda: None)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_review_candidate_generator,
        lambda: generator or FixtureGenerator(),
    )
    if admin is not None:
        monkeypatch.setitem(app.dependency_overrides, dependencies.require_current_admin_user, lambda: admin)
    return TestClient(app)


def test_authenticated_onebot_ingest_consumes_event_and_replay_is_safe(session, admin, monkeypatch):
    _setup_review(session)
    generator = FixtureGenerator()
    client = _client(session, monkeypatch, admin=admin, generator=generator)

    response = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    replay = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "different-transport", "event": _event()},
    )

    assert response.status_code == 202
    assert response.json()["action"] == "review"
    assert response.json()["status"] == "review_pending"
    assert replay.status_code == 202
    assert replay.json()["action"] == "duplicate"
    assert replay.json()["review_event_id"] == response.json()["review_event_id"]
    assert session.query(R12ReviewEvent).count() == 1
    assert generator.calls == 1


def test_main_onebot_webhook_injects_frozen_knowledge_into_candidates(session, admin, monkeypatch):
    _setup_review(session)
    generator = FixtureGenerator()
    knowledge = FixtureKnowledgeService()
    client = _client(
        session,
        monkeypatch,
        admin=admin,
        generator=generator,
        knowledge_service=knowledge,
    )

    response = client.post("/channels/qq/onebot/events", json=_event())

    assert response.status_code == 200
    assert response.json()["action"] == "ignored"
    assert knowledge.calls == 1
    assert len(generator.contexts) == 1
    context = generator.contexts[0]
    assert context["knowledge_retrieval"]["scope"] == "unbound_public"
    assert context["knowledge_retrieval"]["chunks"][0]["chunk_id"] == str(knowledge.chunk.id)
    assert "合成知识证据：隔离测试答案。" in context["messages"][0]["content"]


def test_review_decision_creates_single_outbox_and_feedback(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    event_id = ingest.json()["review_event_id"]

    decision = client.post(
        f"/admin/r12/reviews/{event_id}/decision",
        json={"decision_kind": "candidate", "candidate_order": 3, "send": True},
    )
    duplicate = client.post(
        f"/admin/r12/reviews/{event_id}/decision",
        json={"decision_kind": "candidate", "candidate_order": 3, "send": True},
    )

    assert decision.status_code == 200
    assert decision.json()["final_text"] == "稍等，我确认一下。"
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == decision.json()["id"]
    assert session.query(R12ReviewEvent).count() == 1


def test_outbox_result_persists_message_id_and_only_known_failure_can_retry(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    event_id = ingest.json()["review_event_id"]
    client.post(
        f"/admin/r12/reviews/{event_id}/decision",
        json={"decision_kind": "candidate", "candidate_order": 3, "send": True},
    )
    claimed = client.post(
        "/channels/qq/review/outbox/claim",
        json={"connection_identity": "qqbot-staging", "limit": 20},
    )
    send_row = next(item for item in claimed.json()["items"] if item["message_class"] == "normal")
    failed = client.post(
        f"/channels/qq/review/outbox/{send_row['id']}/result",
        json={
            "connection_identity": "qqbot-staging",
            "outcome": "failed",
            "error_code": "synthetic_rejection",
        },
    )
    assert failed.status_code == 200
    retry = client.post(f"/admin/r12/reviews/outbox/{send_row['id']}/retry")
    assert retry.status_code == 202
    assert retry.json()["status"] == "pending"

    claimed_again = client.post(
        "/channels/qq/review/outbox/claim",
        json={"connection_identity": "qqbot-staging", "limit": 20},
    )
    retried_row = next(item for item in claimed_again.json()["items"] if item["id"] == send_row["id"])
    assert retried_row["attempt_count"] == 2
    sent = client.post(
        f"/channels/qq/review/outbox/{send_row['id']}/result",
        json={
            "connection_identity": "qqbot-staging",
            "outcome": "sent",
            "message_id": "synthetic-message-123",
        },
    )
    assert sent.status_code == 200
    assert sent.json()["external_message_id"] == "synthetic-message-123"
    event = client.get(f"/admin/r12/reviews/{event_id}")
    assert event.json()["outbox"]["external_message_id"] == "synthetic-message-123"

    second_ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event(message_id=502)},
    )
    second_event_id = second_ingest.json()["review_event_id"]
    client.post(
        f"/admin/r12/reviews/{second_event_id}/decision",
        json={"decision_kind": "candidate", "candidate_order": 3, "send": True},
    )
    second_claim = client.post(
        "/channels/qq/review/outbox/claim",
        json={"connection_identity": "qqbot-staging", "limit": 20},
    )
    second_send = next(
        item for item in second_claim.json()["items"] if item["message_class"] == "normal"
    )
    unknown = client.post(
        f"/channels/qq/review/outbox/{second_send['id']}/result",
        json={
            "connection_identity": "qqbot-staging",
            "outcome": "unknown",
            "error_code": "synthetic_timeout",
        },
    )
    assert unknown.status_code == 200
    assert client.post(f"/admin/r12/reviews/outbox/{second_send['id']}/retry").status_code == 409


def test_only_authorized_private_reviewer_can_choose_by_quote(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    event_id = ingest.json()["review_event_id"]
    second_event_payload = _event(message_id=502)
    second_event_payload["group_id"] = 30004
    second_ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": second_event_payload},
    )
    second_event_id = second_ingest.json()["review_event_id"]
    session.add(
        R12ReviewMessageRef(
            connection_identity="qqbot-staging",
            message_id="notification-1",
            review_event_id=UUID(event_id),
            reviewer_qq_user_id="reviewer-1",
        )
    )
    session.add(
        R12ReviewMessageRef(
            connection_identity="qqbot-staging",
            message_id="9002",
            review_event_id=UUID(second_event_id),
            reviewer_qq_user_id="reviewer-1",
        )
    )
    session.commit()

    unauthorized = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=701, message_type="private"),
                "user_id": 99999,
                "group_id": None,
                "message": "1",
            },
        },
    )
    group_number = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": _event(message_id=702, message_type="group"),
        },
    )
    selected = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=703, message_type="private"),
                "user_id": "reviewer-1",
                "group_id": None,
                "message": [
                    {"type": "reply", "data": {"id": "notification-1"}},
                    {"type": "text", "data": {"text": "2"}},
                ],
            },
        },
    )
    replay = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=703, message_type="private"),
                "user_id": "reviewer-1",
                "group_id": None,
                "message": [
                    {"type": "reply", "data": {"id": "notification-1"}},
                    {"type": "text", "data": {"text": "2"}},
                ],
            },
        },
    )
    second_selected = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=705, message_type="private"),
                "user_id": "reviewer-1",
                "group_id": None,
                "message": [{"type": "text", "data": {"text": "4"}}],
                "raw_message": "[CQ:reply,id=9002]4",
            },
        },
    )

    assert unauthorized.status_code == 200
    assert unauthorized.json()["action"] == "unauthorized"
    assert group_number.json()["action"] == "ignored"
    assert selected.status_code == 200
    assert selected.json()["action"] == "selected"
    assert replay.status_code == 200
    assert replay.json()["action"] == "selected"
    assert second_selected.status_code == 200
    assert second_selected.json()["action"] == "selected"
    assert session.query(R12ReviewEvent).filter_by(id=UUID(event_id)).one().status == "decided"
    assert session.query(R12ReviewEvent).filter_by(id=UUID(second_event_id)).one().status == "decided"
    assert session.query(R12ReviewEvent).filter_by(id=UUID(event_id)).one().target_id == "30003"
    assert session.query(R12ReviewEvent).filter_by(id=UUID(second_event_id)).one().target_id == "30004"
    first_decision = session.query(R12ReviewDecision).filter_by(review_event_id=UUID(event_id)).one()
    second_decision = session.query(R12ReviewDecision).filter_by(review_event_id=UUID(second_event_id)).one()
    assert session.get(R12ReviewCandidate, first_decision.candidate_id).display_order == 2
    assert session.get(R12ReviewCandidate, second_decision.candidate_id).display_order == 4
    assert session.query(R12ReviewDecision).count() == 2


def test_conflicting_structured_and_cq_reply_is_not_resolved(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    event_id = UUID(ingest.json()["review_event_id"])
    session.add(
        R12ReviewMessageRef(
            connection_identity="qqbot-staging",
            message_id="structured-notification",
            review_event_id=event_id,
            reviewer_qq_user_id="reviewer-1",
        )
    )
    session.commit()

    response = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=704, message_type="private"),
                "user_id": "reviewer-1",
                "group_id": None,
                "message": [
                    {"type": "reply", "data": {"id": "structured-notification"}},
                    {"type": "text", "data": {"text": "2"}},
                ],
                "raw_message": "[CQ:reply,id=different-notification]2",
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "ignored"
    assert session.get(R12ReviewEvent, event_id).status == "review_pending"
    assert session.query(R12ReviewDecision).filter_by(review_event_id=event_id).count() == 0


def test_string_cq_reply_supports_non_numeric_notification_id(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    event_id = UUID(ingest.json()["review_event_id"])
    session.add(
        R12ReviewMessageRef(
            connection_identity="qqbot-staging",
            message_id="cq-alpha-001",
            review_event_id=event_id,
            reviewer_qq_user_id="reviewer-1",
        )
    )
    session.commit()

    response = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=705, message_type="private"),
                "user_id": "reviewer-1",
                "group_id": None,
                "message": "3",
                "raw_message": "[CQ:reply,id=cq-alpha-001]3",
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "selected"
    assert session.get(R12ReviewEvent, event_id).status == "decided"
    decision = session.query(R12ReviewDecision).filter_by(review_event_id=event_id).one()
    assert session.get(R12ReviewCandidate, decision.candidate_id).display_order == 3


def test_quoted_candidate_cannot_decide_expired_review(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event()},
    )
    event_id = UUID(ingest.json()["review_event_id"])
    session.add(
        R12ReviewMessageRef(
            connection_identity="qqbot-staging",
            message_id="expired-notification",
            review_event_id=event_id,
            reviewer_qq_user_id="reviewer-1",
        )
    )
    review_event = session.get(R12ReviewEvent, event_id)
    review_event.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    response = client.post(
        "/channels/qq/review/commands",
        json={
            "connection_identity": "qqbot-staging",
            "event": {
                **_event(message_id=706, message_type="private"),
                "user_id": "reviewer-1",
                "group_id": None,
                "message": [
                    {"type": "reply", "data": {"id": "expired-notification"}},
                    {"type": "text", "data": {"text": "1"}},
                ],
            },
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "review_expired"
    assert session.get(R12ReviewEvent, event_id).status == "expired"
    assert session.query(R12ReviewDecision).filter_by(review_event_id=event_id).count() == 0


def test_read_only_review_routes_do_not_expire_other_events(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "transport-a", "event": _event()},
    )
    event_id = UUID(ingest.json()["review_event_id"])
    event = session.get(R12ReviewEvent, event_id)
    event.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    listed = client.get("/admin/r12/reviews")
    fetched = client.get(f"/admin/r12/reviews/{event_id}")

    assert listed.status_code == 200
    assert fetched.status_code == 200
    assert session.get(R12ReviewEvent, event_id).status == "review_pending"


def test_admin_routes_require_admin_identity(session, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch)

    response = client.get("/admin/r12/reviews")

    assert response.status_code == 401


def test_send_policy_blocks_active_scope_and_honors_scoped_override(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    blocked = client.post(
        "/channels/qq/review/send-policy",
        json={
            "connection_identity": "qqbot-staging",
            "target_type": "group",
            "target_id": "30003",
        },
    )

    assert blocked.status_code == 200
    assert blocked.json() == {"blocked": True, "mode": "review"}

    set_review_mode(
        session,
        scope_type="group",
        scope_id="30003",
        mode="off",
        passive_enabled=True,
        proactive_enabled=False,
        actor_user_id=admin.id,
    )
    scoped_allow = client.post(
        "/channels/qq/review/send-policy",
        json={
            "connection_identity": "qqbot-staging",
            "target_type": "group",
            "target_id": "30003",
        },
    )

    assert scoped_allow.status_code == 200
    assert scoped_allow.json() == {"blocked": False, "mode": "off"}


def test_send_policy_requires_qq_channel_authorization(session, monkeypatch):
    client = _client(session, monkeypatch, channel_auth=False)

    response = client.post(
        "/channels/qq/review/send-policy",
        json={
            "connection_identity": "qqbot-staging",
            "target_type": "private",
            "target_id": "reviewer-1",
        },
    )

    assert response.status_code == 401


def test_preference_controls_training_freeze_export_and_fixed_evaluation(session, admin, monkeypatch):
    _setup_review(session)
    client = _client(session, monkeypatch, admin=admin)
    ingest = client.post(
        "/channels/qq/review/events",
        json={"connection_identity": "qqbot-staging", "event": _event(message_id=1101)},
    )
    event_id = ingest.json()["review_event_id"]
    decision = client.post(
        f"/admin/r12/reviews/{event_id}/decision",
        json={
            "decision_kind": "edited",
            "candidate_order": 2,
            "final_text": "我先确认请求里的具体条件，再给出准确的处理步骤。",
            "send": False,
        },
    )
    assert decision.status_code == 200

    pending = client.get("/admin/r12/training/samples")
    assert pending.status_code == 200
    sft = next(sample for sample in pending.json() if sample["sample_type"] == "sft")
    dpo = next(sample for sample in pending.json() if sample["sample_type"] == "dpo")
    assert sft["status"] == dpo["status"] == "pending_review"
    assert client.post(
        f"/admin/r12/training/samples/{sft['id']}/decision",
        json={"approved": True},
    ).json()["status"] == "approved"
    assert client.post(
        f"/admin/r12/training/samples/{dpo['id']}/decision",
        json={"approved": True},
    ).json()["status"] == "approved"

    frozen_sft = client.post(
        "/admin/r12/training/datasets/freeze",
        json={"dataset_kind": "sft", "version": "r12b-sft-test-v1"},
    )
    frozen_dpo = client.post(
        "/admin/r12/training/datasets/freeze",
        json={"dataset_kind": "dpo", "version": "r12b-dpo-test-v1"},
    )
    assert frozen_sft.status_code == 201, frozen_sft.text
    assert frozen_dpo.status_code == 201, frozen_dpo.text
    assert frozen_sft.json()["sample_count"] == frozen_dpo.json()["sample_count"] == 1
    exported = client.get(
        f"/admin/r12/training/datasets/{frozen_sft.json()['id']}/export"
    )
    assert exported.status_code == 200, exported.text
    content = exported.json()["jsonl_content"]
    assert hashlib.sha256(content.encode("utf-8")).hexdigest() == exported.json()["sha256"]
    assert session.query(R12TrainingDataset).count() == 2
    assert session.query(R12TrainingSample).filter_by(status="frozen").count() == 2
    assert session.query(TrainingJob).count() == 0

    sft_dataset = session.get(R12TrainingDataset, UUID(frozen_sft.json()["id"]))
    sft_dataset.manifest = {
        **sft_dataset.manifest,
        "jsonl_content": sft_dataset.manifest["jsonl_content"] + '{"tampered":true}\n',
    }
    session.commit()
    tampered_export = client.get(
        f"/admin/r12/training/datasets/{frozen_sft.json()['id']}/export"
    )
    assert tampered_export.status_code == 409
    assert tampered_export.json()["detail"] == "dataset_checksum_mismatch"

    config = client.put(
        "/admin/r12/preferences/config",
        json={"ranking_enabled": False, "prompt_adaptation_enabled": True},
    )
    assert config.status_code == 200
    assert config.json()["ranking_enabled"] is False
    assert session.get(R12PreferenceConfig, 1).ranking_enabled is False
    evaluation = client.post("/admin/r12/preferences/evaluations", json={"seed": 37})
    repeated = client.post("/admin/r12/preferences/evaluations", json={"seed": 37})
    assert evaluation.status_code == repeated.status_code == 201
    assert evaluation.json()["cases"] == repeated.json()["cases"]
    assert evaluation.json()["metrics"]["factual_accuracy"] is None
    assert client.get("/admin/r12/preferences/metrics").json()["data_source"] == "recorded_review_feedback"
