"""Opt-in Web Chat dispatch to one registered GPU pool Worker."""

import base64
from datetime import UTC, datetime
from typing import Annotated, get_args
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.persistence.config import settings
from packages.persistence.models import InferenceJob, Message, SessionRecord, User
from packages.providers.base import ProviderError
from packages.providers.managed_chat import ManagedChatRouter
from packages.providers.pool_chat import ChatModeRouter, PoolProvider
from packages.providers.router import ProviderRouter
from packages.schemas.model_routing import RoutingOptions
from packages.schemas.user import ChatMode, UserChatMessageCreate
from packages.schemas.worker import GPU_POOL_VERSION, WorkerCapability, WorkerStatus
from packages.worker_nodes.service import WorkerNotFoundError, WorkerRegistryService

router = APIRouter(prefix="/user")
CurrentUser = Annotated[User, Depends(dependencies.require_current_user)]
Database = Annotated[Session, Depends(dependencies.get_session)]


def is_pool(worker) -> bool:
    return (worker.worker_id == settings.web_pool_worker_id
            and worker.service_version == GPU_POOL_VERSION)


def explicit_mode_router(
    mode: ChatMode,
    analyze: bool,
    configured: ProviderRouter,
    *,
    pool_worker_id: str | None,
    allow_external_analysis: bool,
) -> ProviderRouter:
    """Build the shared explicit three-mode router (LOCAL_ONLY / EXTERNAL_ONLY / HYBRID_AGENT).

    This is the single source of truth for the explicit-mode semantics used by both
    the Web chat endpoint and the QQ channel:

    * ``LOCAL_ONLY`` — the local pool worker only; a local failure surfaces as an
      error and never delegates the final reply to the cloud provider.
    * ``EXTERNAL_ONLY`` — the configured external provider, still framed by the
      persona and context permissions assembled by ``ChatService``.
    * ``HYBRID_AGENT`` — the local model produces the final reply; the external
      provider is consulted only for a bare reference analysis of the current
      question (never persona, history, or private memory) when ``analyze`` is True.
    """
    if not pool_worker_id:
        if mode != "EXTERNAL_ONLY" or analyze:
            raise HTTPException(409, "未启用多模型聊天")
        return configured
    if analyze and (mode != "HYBRID_AGENT" or not allow_external_analysis):
        raise HTTPException(403, "未授权外部分析")
    local = (PoolProvider(dependencies.SessionLocal, pool_worker_id, WorkerCapability.LLM_INFERENCE)
             if mode != "EXTERNAL_ONLY" else None)
    return ChatModeRouter(mode, local, configured.external, analyze=analyze)


def chat_router(request: UserChatMessageCreate, configured: ProviderRouter) -> ProviderRouter:
    """Web chat: mode and consent come from the authenticated request.

    When no pool worker is configured and the request stays on the default mode
    without external consent, fall back to the legacy global router (which honors
    ``LLM_PROVIDER_MODE``). Any explicit mode/consent requires the pool worker.
    """
    if not settings.web_pool_worker_id:
        if request.model_mode or request.allow_external_analysis:
            raise HTTPException(409, "未启用多模型聊天")
        return configured
    mode = request.model_mode or "LOCAL_ONLY"
    return explicit_mode_router(
        mode,
        request.allow_external_analysis,
        configured,
        pool_worker_id=settings.web_pool_worker_id,
        allow_external_analysis=settings.web_allow_external_analysis,
    )


def managed_chat_router(request: UserChatMessageCreate, configured: ProviderRouter,
                        owner: User, sid: str, selected_file: str | None) -> ManagedChatRouter:
    options = request.routing
    if options is None and request.model_mode is not None:
        options = RoutingOptions(mode=request.model_mode, assist="manual" if request.allow_external_analysis else "off")
    options = options or RoutingOptions()
    if request.consent_once is not None and (not options.model or not request.consent_revision):
        raise HTTPException(422, "本次授权必须确认具体的外部模型及接收方")
    target = settings.web_pool_worker_id
    local = PoolProvider(dependencies.SessionLocal, target, WorkerCapability.LLM_INFERENCE) if target else configured.local
    return ManagedChatRouter(local, dependencies.SessionLocal, options, owner.id, sid, request.content,
                             request.consent_once, selected_file=selected_file, display_name=owner.display_name,
                             consent_revision=request.consent_revision)


def qq_chat_router(
    configured: ProviderRouter,
    *,
    mode: str | None = None,
    allow_external_analysis: bool | None = None,
) -> ProviderRouter:
    """QQ chat: mode and external-analysis authorization come from trusted server
    configuration (``qq_chat_mode`` / ``qq_allow_external_analysis``), never from
    ordinary QQ message text. This removes the legacy ``prefer_local_with_cloud_fallback``
    auto-cloud behavior: LOCAL_ONLY fails clearly instead of falling back to the cloud.
    """
    mode = mode or settings.qq_chat_mode
    external_analysis_allowed = (
        settings.qq_allow_external_analysis
        and (allow_external_analysis if allow_external_analysis is not None else True)
    )
    analyze = external_analysis_allowed and mode == "HYBRID_AGENT"
    return explicit_mode_router(
        mode,
        analyze,
        configured,
        pool_worker_id=settings.web_pool_worker_id,
        allow_external_analysis=external_analysis_allowed,
    )


@router.get("/model-runtime")
def model_runtime(_: CurrentUser, session: Database) -> dict:
    target = settings.web_pool_worker_id
    result = {"enabled": bool(target or settings.web_managed_models_enabled), "modes": list(get_args(ChatMode)),
              "default_mode": "LOCAL_ONLY", "models": [], "queue_depth": 0,
              "managed_models": settings.web_managed_models_enabled,
              "external_analysis_allowed": bool(settings.web_managed_models_enabled or (settings.web_allow_external_analysis and
                                                settings.llm_api_key and settings.llm_base_url
                                                and settings.llm_provider_mode != "local_worker"))}
    if not target:
        return result
    try:
        worker = WorkerRegistryService(session).get(target)
    except WorkerNotFoundError:
        worker = None
    online = worker is not None and is_pool(worker) and worker.effective_status in {WorkerStatus.ONLINE, WorkerStatus.BUSY}
    for kind, cap in (("llm", WorkerCapability.LLM_INFERENCE), ("tts", WorkerCapability.TTS)):
        status = worker.capability_statuses.get(cap) if online else None
        state = {"available": "REGISTERED", "running": "READY", "loading": "LOADING",
                 "inferencing": "INFERENCING", "draining": "DRAINING"}.get(status, "OFFLINE")
        model_info: dict[str, object] = {
            "model_type": kind,
            "state": state,
            "available": state != "OFFLINE",
            "active_requests": int(state == "INFERENCING"),
        }
        if kind == "llm" and online and worker.loaded_model:
            model_info["loaded_model"] = worker.loaded_model
        if kind == "tts" and settings.web_tts_voice_name:
            model_info["voice_name"] = settings.web_tts_voice_name
        result["models"].append(model_info)
    result["queue_depth"] = session.scalar(select(func.count()).select_from(InferenceJob).where(
        InferenceJob.target_worker_id == target, InferenceJob.status == "QUEUED",
        InferenceJob.expires_at > datetime.now(UTC))) or 0
    if worker is not None:
        result["worker"] = {
            "worker_id": worker.worker_id,
            "effective_status": worker.effective_status.value,
            "enabled": worker.enabled,
            "loaded_model": worker.loaded_model,
            "service_version": worker.service_version,
        }
    if online:
        result["gpu"] = {
            "name": worker.gpu_name,
            "total_mib": worker.vram_total_mb,
            "used_mib": worker.vram_used_mb,
            "free_mib": worker.vram_free_mb,
        }
    return result


SPEECH_MAX_SEGMENT_CHARS = 100
SPEECH_SEGMENT_RETRIES = 2

_SENTENCE_END = "。！？!?；;\n"
_SOFT_BREAK = "，,、：:"


class SpeechSegmentRead(BaseModel):
    index: int
    audio_base64: str = Field(min_length=1)


class SpeechSegmentsResponse(BaseModel):
    segments: list[SpeechSegmentRead]
    count: int


def _split_units(text: str, delimiters: str) -> list[str]:
    units: list[str] = []
    buffer = ""
    for char in text:
        buffer += char
        if char in delimiters:
            units.append(buffer)
            buffer = ""
    if buffer:
        units.append(buffer)
    return units


def _hard_split(text: str, size: int) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)]


def segment_speech_text(text: str, max_chars: int = SPEECH_MAX_SEGMENT_CHARS) -> list[str]:
    """Split speech text into ordered segments no longer than ``max_chars``.

    Preserves character order and punctuation. Long runs are broken at
    sentence-ending punctuation first, then at soft (clause) punctuation, and
    only hard-split when a single clause still exceeds ``max_chars``.
    """
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    segments: list[str] = []
    current = ""
    for unit in _split_units(text, _SENTENCE_END):
        if len(unit) > max_chars:
            if current:
                segments.append(current)
                current = ""
            for clause in _split_units(unit, _SOFT_BREAK):
                if len(clause) > max_chars:
                    if current:
                        segments.append(current)
                        current = ""
                    segments.extend(_hard_split(clause, max_chars))
                elif len(current) + len(clause) <= max_chars:
                    current += clause
                else:
                    segments.append(current)
                    current = clause
            continue
        if len(current) + len(unit) <= max_chars:
            current += unit
        else:
            segments.append(current)
            current = unit
    if current:
        segments.append(current)
    return [segment for segment in segments if segment]


@router.post("/sessions/{session_id}/messages/{message_id}/speech", response_model=SpeechSegmentsResponse)
async def speech(session_id: str, message_id: UUID, user: CurrentUser, session: Database) -> SpeechSegmentsResponse:
    target = settings.web_pool_worker_id
    if not target:
        raise HTTPException(404, "未启用本地语音")
    text = session.scalar(select(Message.content).join(SessionRecord).where(
        Message.id == message_id, Message.session_id == session_id, Message.role == "assistant",
        SessionRecord.owner_user_id == user.id, SessionRecord.channel == "web"))
    if not text:
        raise HTTPException(404, "未找到可朗读的回复")
    segments = segment_speech_text(text)
    if not segments:
        raise HTTPException(422, "没有可朗读的内容")
    provider = PoolProvider(dependencies.SessionLocal, target, WorkerCapability.TTS)
    rendered: list[SpeechSegmentRead] = []
    for index, segment in enumerate(segments):
        audio: bytes | None = None
        for attempt in range(SPEECH_SEGMENT_RETRIES + 1):
            try:
                audio = await provider.synthesize(segment)
                break
            except ProviderError:
                if attempt == SPEECH_SEGMENT_RETRIES:
                    raise HTTPException(503, "本地语音合成失败，请检查模型状态")
        if audio is None:
            raise HTTPException(503, "本地语音合成失败，请检查模型状态")
        rendered.append(SpeechSegmentRead(
            index=index,
            audio_base64=base64.b64encode(audio).decode("ascii"),
        ))
    return SpeechSegmentsResponse(segments=rendered, count=len(rendered))
