"""Focused regression tests for R13-06 Aliyun-03 fixes:
- Deterministic message ordering across read paths even with identical timestamps
  and lexicographically inverted UUIDs.
- Heartbeat-aware worker status counts in /admin/overview.
- Enriched /user/model-runtime standby & GPU telemetry.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from apps.control_api import main as control_main
from apps.control_api import web_models
from packages.context_builder.builder import ContextBuilder
from packages.memory.workspace import MemoryWorkspaceFilters, MemoryWorkspaceService
from packages.persistence.models import Message, PersonaVersion, SessionRecord, User, WorkerNode
from packages.schemas.chat import ChatEvent
from packages.schemas.worker import GPU_POOL_VERSION, WorkerRegisterRequest
from packages.worker_nodes.service import WorkerRegistryService


def test_deterministic_message_ordering_same_timestamp_inverted_uuids(session):
    owner = User(id=uuid4(), display_name="Order Tester")
    thread = SessionRecord(id="order-session", owner_user_id=owner.id, channel="web", user_id=str(owner.id))
    persona = PersonaVersion(
        persona_id="inaba",
        version="v-test",
        display_name="Inaba",
        system_prompt="You are Inaba.",
        is_active=True,
    )
    session.add_all([owner, thread, persona])
    session.flush()

    same_ts = datetime(2026, 12, 31, 10, 0, 0, tzinfo=UTC)
    turn1_trace = UUID("00000000-0000-0000-0000-000000000001")
    turn2_trace = UUID("00000000-0000-0000-0000-000000000002")

    # Deliberately assign assistant a lexicographically SMALLER UUID than user
    # within each turn, and give all four rows the exact same created_at.
    session.add_all(
        [
            Message(
                id=UUID("00000000-0000-0000-0000-000000000010"),
                session_id=thread.id,
                role="assistant",
                content="A1",
                trace_id=turn1_trace,
                created_at=same_ts,
                updated_at=same_ts,
            ),
            Message(
                id=UUID("ffffffff-ffff-ffff-ffff-fffffffffff1"),
                session_id=thread.id,
                role="user",
                content="U1",
                trace_id=turn1_trace,
                created_at=same_ts,
                updated_at=same_ts,
            ),
            Message(
                id=UUID("00000000-0000-0000-0000-000000000020"),
                session_id=thread.id,
                role="assistant",
                content="A2",
                trace_id=turn2_trace,
                created_at=same_ts,
                updated_at=same_ts,
            ),
            Message(
                id=UUID("ffffffff-ffff-ffff-ffff-fffffffffff2"),
                session_id=thread.id,
                role="user",
                content="U2",
                trace_id=turn2_trace,
                created_at=same_ts,
                updated_at=same_ts,
            ),
        ]
    )
    session.flush()

    listed = control_main.list_user_session_messages(thread.id, owner, session)
    assert [(m.role, m.content) for m in listed] == [
        ("user", "U1"),
        ("assistant", "A1"),
        ("user", "U2"),
        ("assistant", "A2"),
    ]

    context = ContextBuilder(session).build(
        ChatEvent(
            event_id=uuid4(),
            trace_id=uuid4(),
            timestamp=datetime.now(UTC),
            channel="web",
            user_id=str(owner.id),
            session_id=thread.id,
            text="U3",
        ),
        runtime_mode="local",
    )
    assert [(m["role"], m["content"]) for m in context.recent_messages] == [
        ("user", "U1"),
        ("assistant", "A1"),
        ("user", "U2"),
        ("assistant", "A2"),
    ]

    admin_sessions = control_main.get_admin_sessions(owner, session)
    matched = next(item for item in admin_sessions if item.id == thread.id)
    assert matched.last_message_preview == "A2"

    turns_asc = MemoryWorkspaceService(session).turns(
        MemoryWorkspaceFilters(session_id=thread.id, page=1, limit=10),
        sort_by="created_at",
        sort_order="asc",
    )
    assert [(t.role, t.preview) for t in turns_asc] == [
        ("user", "U1"),
        ("assistant", "A1"),
        ("user", "U2"),
        ("assistant", "A2"),
    ]


def test_effective_worker_statuses_counts_stale_workers_as_offline(session):
    fresh = WorkerNode(
        id=uuid4(),
        worker_id="fresh-worker",
        node_name="fresh-worker",
        status="ONLINE",
        capabilities=["llm.inference"],
        capability_statuses={"llm.inference": "available"},
        last_heartbeat_at=datetime.now(UTC),
        enabled=True,
    )
    stale = WorkerNode(
        id=uuid4(),
        worker_id="stale-worker",
        node_name="stale-worker",
        status="ONLINE",
        capabilities=["llm.inference"],
        capability_statuses={"llm.inference": "available"},
        last_heartbeat_at=datetime.now(UTC) - timedelta(hours=2),
        enabled=True,
    )
    session.add_all([fresh, stale])
    session.flush()

    counts = control_main._effective_worker_statuses(session)
    assert counts == {"ONLINE": 1, "OFFLINE": 1}


def test_model_runtime_includes_gpu_name_total_and_standby_worker_metadata(session, monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "r13-06-web-01")
    user = User(id=uuid4(), display_name="Viewer")
    session.add(user)
    WorkerRegistryService(session).register(
        WorkerRegisterRequest(
            worker_id="r13-06-web-01",
            capabilities=["llm.inference", "tts"],
            service_version=GPU_POOL_VERSION,
            capability_statuses={"llm.inference": "available", "tts": "available"},
            gpu_name="NVIDIA GeForce RTX 5090",
            vram_total_mb=32607,
            vram_used_mb=3148,
            vram_free_mb=28954,
            loaded_model=None,
        )
    )
    session.flush()

    payload = web_models.model_runtime(user, session)
    assert payload["enabled"] is True
    assert payload["models"] == [
        {"model_type": "llm", "state": "REGISTERED", "available": True, "active_requests": 0},
        {"model_type": "tts", "state": "REGISTERED", "available": True, "active_requests": 0},
    ]
    assert payload["gpu"] == {
        "name": "NVIDIA GeForce RTX 5090",
        "total_mib": 32607,
        "used_mib": 3148,
        "free_mib": 28954,
    }
    assert payload["worker"] == {
        "worker_id": "r13-06-web-01",
        "effective_status": "ONLINE",
        "enabled": True,
        "loaded_model": None,
        "service_version": GPU_POOL_VERSION,
    }
