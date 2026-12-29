"""Opt-in Web Chat dispatch to one registered GPU pool Worker."""

from datetime import UTC, datetime
from typing import Annotated, get_args
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.persistence.config import settings
from packages.persistence.models import InferenceJob, Message, SessionRecord, User
from packages.providers.base import ProviderError
from packages.providers.pool_chat import PoolProvider, WebChatRouter
from packages.providers.router import ProviderRouter
from packages.schemas.user import ChatMode, UserChatMessageCreate
from packages.schemas.worker import GPU_POOL_VERSION, WorkerCapability, WorkerStatus
from packages.worker_nodes.service import WorkerNotFoundError, WorkerRegistryService

router = APIRouter(prefix="/user")
CurrentUser = Annotated[User, Depends(dependencies.require_current_user)]
Database = Annotated[Session, Depends(dependencies.get_session)]


def is_pool(worker) -> bool:
    return (worker.worker_id == settings.web_pool_worker_id
            and worker.service_version == GPU_POOL_VERSION)


def chat_router(request: UserChatMessageCreate, configured: ProviderRouter) -> ProviderRouter:
    if not settings.web_pool_worker_id:
        if request.model_mode or request.allow_external_analysis:
            raise HTTPException(409, "未启用多模型聊天")
        return configured
    mode = request.model_mode or "LOCAL_ONLY"
    if request.allow_external_analysis and (
        mode != "HYBRID_AGENT" or not settings.web_allow_external_analysis
    ):
        raise HTTPException(403, "未授权外部分析")
    local = PoolProvider(dependencies.SessionLocal, settings.web_pool_worker_id,
                         WorkerCapability.LLM_INFERENCE) if mode != "EXTERNAL_ONLY" else None
    return WebChatRouter(mode, local, configured.external, analyze=request.allow_external_analysis)


@router.get("/model-runtime")
def model_runtime(_: CurrentUser, session: Database) -> dict:
    target = settings.web_pool_worker_id
    result = {"enabled": bool(target), "modes": list(get_args(ChatMode)),
              "default_mode": "LOCAL_ONLY", "models": [], "queue_depth": 0,
              "external_analysis_allowed": bool(settings.web_allow_external_analysis and
                                                settings.llm_api_key and settings.llm_base_url
                                                and settings.llm_provider_mode != "local_worker")}
    if not target:
        return result
    try:
        worker = WorkerRegistryService(session).get(target)
    except WorkerNotFoundError:
        worker = None
    online = worker and is_pool(worker) and worker.effective_status in {WorkerStatus.ONLINE, WorkerStatus.BUSY}
    for kind, cap in (("llm", WorkerCapability.LLM_INFERENCE), ("tts", WorkerCapability.TTS)):
        status = worker.capability_statuses.get(cap) if online else None
        state = {"available": "REGISTERED", "running": "READY", "loading": "LOADING",
                 "inferencing": "INFERENCING", "draining": "DRAINING"}.get(status, "OFFLINE")
        result["models"].append({"model_type": kind, "state": state,
                                 "available": state != "OFFLINE",
                                 "active_requests": int(state == "INFERENCING")})
    result["queue_depth"] = session.scalar(select(func.count()).select_from(InferenceJob).where(
        InferenceJob.target_worker_id == target, InferenceJob.status == "QUEUED",
        InferenceJob.expires_at > datetime.now(UTC))) or 0
    if online:
        result["gpu"] = {"used_mib": worker.vram_used_mb, "free_mib": worker.vram_free_mb}
    return result


@router.post("/sessions/{session_id}/messages/{message_id}/speech")
async def speech(session_id: str, message_id: UUID, user: CurrentUser, session: Database) -> Response:
    target = settings.web_pool_worker_id
    if not target:
        raise HTTPException(404, "未启用本地语音")
    text = session.scalar(select(Message.content).join(SessionRecord).where(
        Message.id == message_id, Message.session_id == session_id, Message.role == "assistant",
        SessionRecord.owner_user_id == user.id, SessionRecord.channel == "web"))
    if not text:
        raise HTTPException(404, "未找到可朗读的回复")
    if len(text) > 100:
        raise HTTPException(422, "当前语音仅支持 100 字以内的回复")
    provider = PoolProvider(dependencies.SessionLocal, target, WorkerCapability.TTS)
    try:
        audio = await provider.synthesize(text)
    except ProviderError as exc:
        raise HTTPException(503, "本地语音合成失败，请检查模型状态") from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})
