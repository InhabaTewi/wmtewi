from dataclasses import dataclass
import hashlib
import json
from time import perf_counter
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.providers.base import ProviderError, ProviderResponseError, ProviderUnavailableError
from packages.providers.router import ProviderRouter
from packages.reviews.preferences import preference_instruction


class CandidateOptionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal["direct", "warm", "contextual", "alternative"]
    speech: str = Field(min_length=1, max_length=8000)


class CandidateSetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[CandidateOptionResponse] = Field(min_length=4, max_length=4)

@dataclass(frozen=True)
class CandidateDraft:
    content: str
    model_version: str | None
    generation_parameters: dict[str, object]
    trace_id: UUID | None = None
    provider_name: str | None = None
    runtime_mode: str | None = None
    duration_ms: int | None = None
    request_messages_sha256: str | None = None
    chat_template_kwargs: dict[str, object] | None = None
    trace_payload: dict[str, object] | None = None


class CandidateGenerationError(Exception):
    def __init__(
        self,
        code: str,
        *,
        trace_id: UUID | None = None,
        provider_name: str | None = None,
        model_version: str | None = None,
        runtime_mode: str | None = None,
        duration_ms: int | None = None,
        candidate_index: int | None = None,
        request_messages_sha256: str | None = None,
        chat_template_kwargs: dict[str, object] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.trace_id = trace_id
        self.provider_name = provider_name
        self.model_version = model_version
        self.runtime_mode = runtime_mode
        self.duration_ms = duration_ms
        self.candidate_index = candidate_index
        self.request_messages_sha256 = request_messages_sha256
        self.chat_template_kwargs = chat_template_kwargs


class ReviewCandidateGenerator(Protocol):
    async def generate(
        self,
        context_snapshot: dict[str, object],
        *,
        count: int,
        trace_id: str,
    ) -> list[CandidateDraft]: ...


class UnavailableReviewCandidateGenerator:
    async def generate(
        self,
        context_snapshot: dict[str, object],
        *,
        count: int,
        trace_id: str,
    ) -> list[CandidateDraft]:
        del context_snapshot, count, trace_id
        raise CandidateGenerationError("candidate_generator_not_configured")


class ProviderRouterReviewCandidateGenerator:
    def __init__(self, router: ProviderRouter) -> None:
        self.router = router

    async def generate(
        self,
        context_snapshot: dict[str, object],
        *,
        count: int,
        trace_id: str,
    ) -> list[CandidateDraft]:
        if count != 4:
            raise CandidateGenerationError("unsupported_candidate_count")
        frozen_messages = context_snapshot.get("messages")
        if not isinstance(frozen_messages, list) or not all(
            isinstance(message, dict)
            and isinstance(message.get("role"), str)
            and isinstance(message.get("content"), str)
            for message in frozen_messages
        ):
            raise CandidateGenerationError("invalid_frozen_context")

        route = await self.router.select()
        preference_hints = context_snapshot.get("preference_hints")
        preference_prompt = (
            preference_instruction(preference_hints)
            if isinstance(preference_hints, dict)
            else ""
        )
        knowledge_retrieval = context_snapshot.get("knowledge_retrieval")
        has_knowledge_evidence = (
            isinstance(knowledge_retrieval, dict)
            and knowledge_retrieval.get("status") == "matched"
            and bool(knowledge_retrieval.get("chunks"))
        )
        has_history = len(frozen_messages) > 2
        third_strategy = (
            "指出检索资料中的依据"
            if has_knowledge_evidence
            else "仅依据相关上下文补充信息；无依据时说明不确定"
            if has_history
            else "补充有依据的背景；无依据时说明不确定"
        )
        strategy_descriptions = {
            "direct": "直接、简洁地回应重点",
            "warm": "自然亲切地回应，保留角色性格但不写客服套话",
            "contextual": third_strategy,
            "alternative": "用不同的表达或回答策略回应，不得只换同义词",
        }
        instructions = (
            f"已审核偏好：{preference_prompt}\n"
            "请基于完整上下文一次生成四条真正不同、均可直接审核的中文回复。"
            "四条必须分别使用且仅使用以下策略各一次："
            + "; ".join(f"{key}={value}" for key, value in strategy_descriptions.items())
            + "。候选必须保持事实、Persona 和上下文一致；不得捏造记忆或检索事实；"
            "避免客服式套话；不要习惯性追问。只返回结构化候选，不展示推理。"
        )
        messages = [
            {"role": message["role"], "content": message["content"]}
            for message in frozen_messages
        ]
        if messages and messages[0]["role"] == "system":
            messages[0]["content"] = f"{messages[0]['content']}\n\n{instructions}"
        else:
            messages.insert(0, {"role": "system", "content": instructions})

        candidate_trace_id = uuid4()
        request_messages_sha256 = hashlib.sha256(
            json.dumps(messages, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        provider_model = str(getattr(route.provider, "model_id", "")).casefold()
        chat_template_kwargs = (
            {"enable_thinking": False}
            if route.provider.name == "external-openai"
            and ("qwen35" in provider_model or "qwen3.5" in provider_model)
            else None
        )
        started = perf_counter()
        try:
            if chat_template_kwargs is None:
                response, actual_route = await self.router.generate(
                    messages,
                    CandidateSetResponse,
                    trace_id=str(candidate_trace_id),
                    route=route,
                )
            else:
                response, actual_route = await self.router.generate(
                    messages,
                    CandidateSetResponse,
                    trace_id=str(candidate_trace_id),
                    route=route,
                    chat_template_kwargs=chat_template_kwargs,
                )
        except ProviderError as exc:
            duration_ms = round((perf_counter() - started) * 1000)
            error_code = (
                "provider_invalid_response"
                if isinstance(exc, ProviderResponseError)
                else "provider_unavailable"
                if isinstance(exc, ProviderUnavailableError)
                else "provider_error"
            )
            model_name = getattr(route.provider, "model", None) or getattr(route.provider, "model_id", None)
            model_version = f"{route.provider.name}:{model_name}" if model_name else route.provider.name
            raise CandidateGenerationError(
                error_code,
                trace_id=candidate_trace_id,
                provider_name=route.provider.name,
                model_version=model_version,
                runtime_mode=route.runtime_mode,
                duration_ms=duration_ms,
                request_messages_sha256=request_messages_sha256,
                chat_template_kwargs=chat_template_kwargs,
            ) from exc
        if not isinstance(response, CandidateSetResponse):
            raise CandidateGenerationError("invalid_provider_response")

        model_name = getattr(actual_route.provider, "model", None) or getattr(
            actual_route.provider, "model_id", None
        )
        model_version = (
            f"{actual_route.provider.name}:{model_name}" if model_name else actual_route.provider.name
        )
        duration_ms = round((perf_counter() - started) * 1000)
        raw_candidates = [
            {"strategy": item.strategy, "speech": item.speech}
            for item in response.candidates
        ]
        response_sha256 = hashlib.sha256(
            json.dumps(raw_candidates, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        trace_payload = {
            "status": "completed",
            "attempt_kind": "candidate_set",
            "response_sha256": response_sha256,
            "response_candidates": raw_candidates,
        }
        return [
            CandidateDraft(
                content=item.speech,
                model_version=model_version,
                generation_parameters={
                    "candidate_index": index,
                    "candidate_strategy": item.strategy,
                    "shared_context": True,
                    "trace_id": str(candidate_trace_id),
                    "provider": actual_route.provider.name,
                    "runtime_mode": actual_route.runtime_mode,
                    "duration_ms": duration_ms,
                    "request_messages_sha256": request_messages_sha256,
                    "response_sha256": response_sha256,
                    **(
                        {"chat_template_kwargs": chat_template_kwargs}
                        if chat_template_kwargs is not None
                        else {}
                    ),
                },
                trace_id=candidate_trace_id,
                provider_name=actual_route.provider.name,
                runtime_mode=actual_route.runtime_mode,
                duration_ms=duration_ms,
                request_messages_sha256=request_messages_sha256,
                chat_template_kwargs=chat_template_kwargs,
                trace_payload=trace_payload,
            )
            for index, item in enumerate(response.candidates, start=1)
        ]
