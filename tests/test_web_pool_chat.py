import base64
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from apps.control_api import web_models
from apps.local_model_worker.pool_worker import PoolWorker
from packages.persistence.models import Message, SessionRecord, User
from packages.providers.base import ProviderUnavailableError
from packages.providers.pool_chat import Analysis, ChatModeRouter, PoolProvider
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.user import UserChatMessageCreate
from packages.schemas.worker import GPU_POOL_VERSION, WorkerCapability, WorkerRegisterRequest
from packages.worker_nodes.service import WorkerRegistryService


def provider(label):
    return Mock(name=label, model_id=label, health=AsyncMock(return_value=True),
                generate=AsyncMock(return_value=AgentResponse(speech=label)))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["LOCAL_ONLY", "HYBRID_AGENT"])
async def test_local_failure_never_delegates_final_speech(mode):
    external, local = provider("api"), provider("local")
    local.generate.side_effect = ProviderUnavailableError("offline")
    with pytest.raises(ProviderUnavailableError):
        await ChatModeRouter(mode, local, external).generate([], AgentResponse, "trace")
    external.health.assert_not_called()
    external.generate.assert_not_called()


@pytest.mark.asyncio
async def test_external_only_uses_context_without_local_health_check():
    external, local = provider("api"), provider("local")
    messages = [{"role": "system", "content": "persona and knowledge"}]
    response, route = await ChatModeRouter("EXTERNAL_ONLY", local, external).generate(
        messages, AgentResponse, "trace")
    external.generate.assert_awaited_once_with(messages, AgentResponse, "trace")
    assert response.speech == "api" and route.runtime_mode == "api"
    local.health.assert_not_called()


@pytest.mark.asyncio
async def test_hybrid_requires_permission_and_keeps_context_local(monkeypatch):
    external, local = provider("api"), provider("local")
    external.generate.return_value = Analysis(analysis="reference")
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "pool")
    monkeypatch.setattr(web_models.settings, "web_allow_external_analysis", False)
    request = UserChatMessageCreate(content="task", model_mode="HYBRID_AGENT", allow_external_analysis=True)
    with pytest.raises(HTTPException) as rejected:
        web_models.chat_router(request, ProviderRouter(external))
    assert rejected.value.status_code == 403
    messages = [{"role": "system", "content": "private"}, {"role": "user", "content": "task"}]
    response, route = await ChatModeRouter("HYBRID_AGENT", local, external, analyze=True).generate(
        messages, AgentResponse, "trace", current_user_text="task")
    assert response.speech == "local" and route.runtime_mode == "local"
    assert "private" not in str(external.generate.await_args)
    assert "reference" in local.generate.await_args.args[0][-1]["content"]
    assert route.trace_metadata["external_analysis"]


def test_cold_pool_selects_registered_capability_not_resident_model(session, monkeypatch):
    worker = WorkerRegistryService(session).register(WorkerRegisterRequest(
        worker_id="pool", capabilities=["llm.inference"], service_version=GPU_POOL_VERSION,
        capability_statuses={"llm.inference": "available"}, loaded_model=None))
    llm = PoolProvider(None, "pool", WorkerCapability.LLM_INFERENCE)
    tts = PoolProvider(None, "pool", WorkerCapability.TTS)
    for target in (llm, tts):
        monkeypatch.setattr(target, "_list_workers", lambda: [worker])
    assert llm._select_worker().model_alias == "qwen-test"
    assert tts._select_worker() is None


@pytest.mark.asyncio
async def test_speech_is_bound_to_owned_assistant_message(session, monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "pool")
    owner, other = User(id=uuid4(), display_name="a"), User(id=uuid4(), display_name="b")
    thread = SessionRecord(id="web", owner_user_id=owner.id, channel="web", user_id=str(owner.id))
    reply = Message(session_id="web", role="assistant", content="你好")
    prompt = Message(session_id="web", role="user", content="问题")
    session.add_all([owner, other, thread, reply, prompt])
    session.flush()
    voice = AsyncMock(return_value=b"validated wav")
    monkeypatch.setattr(PoolProvider, "synthesize", voice)
    for user, message in ((other, reply), (owner, prompt)):
        with pytest.raises(HTTPException) as denied:
            await web_models.speech("web", message.id, user, session)
        assert denied.value.status_code == 404
    voice.assert_not_awaited()
    result = await web_models.speech("web", reply.id, owner, session)
    voice.assert_awaited_once_with("你好")
    assert result.count == 1 and len(result.segments) == 1
    assert result.segments[0].index == 0
    assert result.segments[0].audio_base64 == base64.b64encode(b"validated wav").decode("ascii")


def test_segment_speech_text_keeps_short_text_intact():
    assert web_models.segment_speech_text("你好") == ["你好"]
    assert web_models.segment_speech_text("你好。" * 30) == ["你好。" * 30]


def test_segment_speech_text_splits_long_text_at_sentence_boundaries():
    text = "短句。" * 40
    segments = web_models.segment_speech_text(text)
    assert "".join(segments) == text
    assert len(segments) == 2
    assert all(len(segment) <= 100 for segment in segments)


def test_segment_speech_text_hard_splits_when_no_punctuation():
    text = "啊" * 150
    segments = web_models.segment_speech_text(text)
    assert "".join(segments) == text
    assert segments == ["啊" * 100, "啊" * 50]


def test_segment_speech_text_preserves_order_and_punctuation():
    text = "第一句。第二句！第三句？" * 10
    segments = web_models.segment_speech_text(text)
    assert "".join(segments) == text
    assert all(len(segment) <= 100 for segment in segments)


@pytest.mark.asyncio
async def test_speech_retries_only_failed_segment(session, monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "pool")
    owner = User(id=uuid4(), display_name="a")
    thread = SessionRecord(id="web", owner_user_id=owner.id, channel="web", user_id=str(owner.id))
    reply = Message(session_id="web", role="assistant", content="短句。" * 40)
    session.add_all([owner, thread, reply])
    session.flush()
    calls: list[str] = []

    async def fake_synthesize(self, text: str) -> bytes:
        calls.append(text)
        if len(calls) == 2:
            raise ProviderUnavailableError("transient")
        return b"audio"

    monkeypatch.setattr(PoolProvider, "synthesize", fake_synthesize)
    result = await web_models.speech("web", reply.id, owner, session)
    assert result.count == 2
    assert len(calls) == 3
    assert calls[0] == "短句。" * 33
    assert calls[1] == "短句。" * 7
    assert calls[2] == "短句。" * 7
    assert all(segment.audio_base64 == base64.b64encode(b"audio").decode("ascii") for segment in result.segments)


def test_pool_refuses_wrong_job_schema_before_lease():
    pool = Mock()
    claim = Mock(worker_id="pool", model_alias="tts-test", model_version_requirement=None,
                 payload=Mock(job_type="local_inference", response_schema={"name": "AgentResponse"}))
    with pytest.raises(ValueError, match="UNSUPPORTED_POOL_RESPONSE"):
        PoolWorker("pool", Mock(), pool).execute(claim)
    pool.lease.assert_not_called()


# ---------------------------------------------------------------------------
# QQ explicit three-mode routing (web_models.qq_chat_router)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "qq_mode, expected_mode, has_local",
    [("LOCAL_ONLY", "local_worker", True), ("EXTERNAL_ONLY", "cloud", False), ("HYBRID_AGENT", "local_worker", True)],
)
def test_qq_chat_router_maps_config_to_explicit_mode(qq_mode, expected_mode, has_local, monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "pool")
    monkeypatch.setattr(web_models.settings, "qq_chat_mode", qq_mode)
    monkeypatch.setattr(web_models.settings, "qq_allow_external_analysis", False)
    router = web_models.qq_chat_router(ProviderRouter(external=provider("api")))
    assert isinstance(router, ChatModeRouter)
    assert router.chat_mode == qq_mode and router.mode == expected_mode
    assert router.analyze is False
    assert (router.local is not None) is has_local
    if has_local:
        assert isinstance(router.local, PoolProvider)


def test_qq_hybrid_analysis_is_authorized_by_trusted_config(monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "pool")
    monkeypatch.setattr(web_models.settings, "qq_chat_mode", "HYBRID_AGENT")
    monkeypatch.setattr(web_models.settings, "qq_allow_external_analysis", False)
    assert web_models.qq_chat_router(ProviderRouter(external=provider("api"))).analyze is False
    monkeypatch.setattr(web_models.settings, "qq_allow_external_analysis", True)
    assert web_models.qq_chat_router(ProviderRouter(external=provider("api"))).analyze is True


def test_qq_hybrid_analysis_ignored_outside_hybrid_mode(monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", "pool")
    monkeypatch.setattr(web_models.settings, "qq_chat_mode", "EXTERNAL_ONLY")
    monkeypatch.setattr(web_models.settings, "qq_allow_external_analysis", True)
    router = web_models.qq_chat_router(ProviderRouter(external=provider("api")))
    assert router.analyze is False


def test_qq_local_mode_without_pool_worker_fails(monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", None)
    monkeypatch.setattr(web_models.settings, "qq_chat_mode", "LOCAL_ONLY")
    with pytest.raises(HTTPException) as exc:
        web_models.qq_chat_router(ProviderRouter(external=provider("api")))
    assert exc.value.status_code == 409


def test_qq_external_only_works_without_pool_worker(monkeypatch):
    monkeypatch.setattr(web_models.settings, "web_pool_worker_id", None)
    monkeypatch.setattr(web_models.settings, "qq_chat_mode", "EXTERNAL_ONLY")
    router = web_models.qq_chat_router(ProviderRouter(external=provider("api")))
    assert router.mode == "cloud"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["LOCAL_ONLY", "HYBRID_AGENT"])
async def test_qq_local_offline_fails_without_cloud_fallback(mode):
    external, local = provider("api"), provider("local")
    local.generate.side_effect = ProviderUnavailableError("offline")
    with pytest.raises(ProviderUnavailableError):
        await ChatModeRouter(mode, local, external).generate(
            [{"role": "user", "content": "问题"}], AgentResponse, "trace")
    external.generate.assert_not_called()


@pytest.mark.asyncio
async def test_qq_hybrid_keeps_external_scope_to_current_question():
    external, local = provider("api"), provider("local")
    external.generate.return_value = Analysis(analysis="reference")
    messages = [
        {"role": "system", "content": "private persona and history"},
        {"role": "user", "content": "private retrieved data\n\ntask"},
    ]
    response, route = await ChatModeRouter("HYBRID_AGENT", local, external, analyze=True).generate(
        messages, AgentResponse, "trace", current_user_text="task")
    assert response.speech == "local" and route.runtime_mode == "local"
    assert "private persona and history" not in str(external.generate.await_args)
    assert "private retrieved data" not in str(external.generate.await_args)
    assert "private retrieved data" in str(local.generate.await_args)
    assert "task" in str(external.generate.await_args)
    assert route.trace_metadata["external_analysis"] is True
