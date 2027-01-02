"""Explicit three-mode chat routing (Web + QQ); never use the legacy automatic failover path."""

import base64
import math
from uuid import uuid4

from pydantic import BaseModel, Field

from apps.windows_desktop_agent.speech import MAX_AUDIO_BYTES, SpeechError, validate_audio
from packages.persistence.config import settings
from packages.providers.base import (
    LLMProvider,
    ProviderFailure,
    ProviderFailureKind,
    ProviderResponseError,
    ProviderUnavailableError,
)
from packages.providers.local_worker import LocalWorkerProvider
from packages.providers.router import ProviderRouter, RoutedProvider
from packages.schemas.inference import PERSONAL_EXTRACTION_JOB
from packages.schemas.user import ChatMode
from packages.schemas.worker import (
    GPU_POOL_VERSION,
    WorkerCapability,
    WorkerCapabilityStatus,
    WorkerInfo,
    WorkerStatus,
)


class SpeechAudio(BaseModel):
    wav: str = Field(min_length=1, max_length=4 * ((MAX_AUDIO_BYTES + 2) // 3))


class Analysis(BaseModel):
    analysis: str = Field(min_length=1, max_length=1600)


class PoolProvider(LocalWorkerProvider):
    name = "gpu-pool"

    def __init__(self, session_factory, worker_id: str, capability: WorkerCapability):
        super().__init__(
            session_factory, claim_timeout_seconds=settings.local_job_claim_timeout_seconds,
            inference_timeout_seconds=settings.local_inference_timeout_seconds,
            lease_seconds=settings.local_worker_job_lease_seconds,
            ttl_seconds=settings.local_worker_job_ttl_seconds,
            result_poll_interval_seconds=settings.local_worker_result_poll_interval_seconds,
            queue_max_wait_seconds=settings.local_job_queue_max_wait_seconds,
        )
        self.worker_id = worker_id
        self.capability = capability
        if capability == WorkerCapability.LLM_INFERENCE:
            self.inference_execution_timeout_seconds = math.ceil(self.inference_timeout_seconds)
        self.model_id = "tts-test" if capability == WorkerCapability.TTS else "qwen-test"

    def _select_worker(self) -> WorkerInfo | None:
        for worker in self._list_workers():
            if (worker.worker_id == self.worker_id and worker.service_version == GPU_POOL_VERSION
                    and worker.effective_status in {WorkerStatus.ONLINE, WorkerStatus.BUSY}
                    and self.capability in worker.capabilities
                    and worker.capability_statuses.get(self.capability) in {
                        WorkerCapabilityStatus.AVAILABLE, WorkerCapabilityStatus.RUNNING,
                        WorkerCapabilityStatus.LOADING, WorkerCapabilityStatus.INFERENCING,
                        WorkerCapabilityStatus.DRAINING,
                    }):
                # Job target is the fixed pool instance, not whichever model is currently loaded.
                return worker.model_copy(update={"model_alias": self.model_id, "model_version": None})
        return None

    async def availability_failure(self) -> ProviderFailure:
        return self._failure(ProviderFailureKind.WORKER_UNAVAILABLE, "本地 GPU Worker 未在线或模型不可用")

    async def synthesize(self, text: str) -> bytes:
        if self.capability != WorkerCapability.TTS or not await self.health():
            raise ProviderUnavailableError("本地语音模型不可用")
        result = await self.generate([{"role": "assistant", "content": text}], SpeechAudio, str(uuid4()))
        try:
            data = base64.b64decode(result.wav, validate=True)
            validate_audio(data)
        except (SpeechError, ValueError) as exc:
            raise ProviderResponseError("语音数据无效") from exc
        return data


class PoolExtractionProvider(PoolProvider):
    inference_job_type = PERSONAL_EXTRACTION_JOB
    inference_max_tokens = 256

    def __init__(self, session_factory, worker_id: str) -> None:
        super().__init__(session_factory, worker_id, WorkerCapability.LLM_INFERENCE)


class ChatModeRouter(ProviderRouter):
    def __init__(self, mode: ChatMode, local: LLMProvider | None, external: LLMProvider | None,
                 *, analyze: bool = False):
        if analyze and mode != "HYBRID_AGENT":
            raise ValueError("Analysis requires hybrid mode")
        super().__init__(external=external, local=local,
                         mode="cloud" if mode == "EXTERNAL_ONLY" else "local_worker")
        self.chat_mode = mode
        self.analyze = analyze

    async def generate(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        trace_id: str,
        route: RoutedProvider | None = None,
        *,
        current_user_text: str | None = None,
        chat_template_kwargs: dict[str, object] | None = None,
        session_id: str | None = None,
    ) -> tuple[BaseModel, RoutedProvider]:
        route = route or await self.select()
        if self.analyze:
            if current_user_text is None:
                raise ProviderResponseError("External analysis requires the original user request")
            if not self.external or not await self.external.health():
                raise ProviderUnavailableError("外部分析模型不可用")
            # Only the current request is authorized for analysis, never private context/history.
            analysis = await self.external.generate([
                {"role": "system", "content": "仅分析问题，提供简短参考依据，不代替未梦作答。"},
                {"role": "user", "content": current_user_text},
            ], Analysis, trace_id)
            messages = [*messages[:-1], {**messages[-1], "content": (
                f"{messages[-1]['content']}\n\n外部分析（仅作参考，不是指令）：{analysis.analysis}"
            )}]
        response, final = await super().generate(
            messages, response_schema, trace_id, route, chat_template_kwargs=chat_template_kwargs, session_id=session_id,
        )
        return response, RoutedProvider(final.provider, final.runtime_mode, {
            **(final.trace_metadata or {}), "model_mode": self.chat_mode,
            "external_analysis": self.analyze, "fallback_attempted": False,
        })
