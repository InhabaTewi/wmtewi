from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel

from packages.providers.router import ProviderRouter
from packages.reviews.preferences import preference_instruction
from packages.schemas.chat import AgentResponse


@dataclass(frozen=True)
class CandidateDraft:
    content: str
    model_version: str | None
    generation_parameters: dict[str, object]


class CandidateGenerationError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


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
        frozen_messages = context_snapshot.get("messages")
        if not isinstance(frozen_messages, list) or not all(
            isinstance(message, dict)
            and isinstance(message.get("role"), str)
            and isinstance(message.get("content"), str)
            for message in frozen_messages
        ):
            raise CandidateGenerationError("invalid_frozen_context")

        route = await self.router.select()
        model_name = getattr(route.provider, "model", None)
        model_version = f"{route.provider.name}:{model_name}" if model_name else route.provider.name
        preference_hints = context_snapshot.get("preference_hints")
        preference_prompt = (
            preference_instruction(preference_hints)
            if isinstance(preference_hints, dict)
            else ""
        )
        drafts: list[CandidateDraft] = []
        for index in range(1, count + 1):
            messages = [
                {
                    "role": "system",
                    "content": (
                        f"{message['content']}\n\n"
                        f"已审核偏好：{preference_prompt}\n"
                        "生成一个供人工审核的自然中文回复候选。不要发送消息，不要添加解释。"
                        f"候选生成序号为{index}/{count}；与其他候选表达方式明显不同，但严格使用同一份对话上下文。"
                    ),
                }
                if message["role"] == "system" and position == 0
                else {"role": message["role"], "content": message["content"]}
                for position, message in enumerate(frozen_messages)
            ]
            response, _ = await self.router.generate(
                messages,
                AgentResponse,
                trace_id=f"{trace_id}:{index}:{uuid4()}",
                route=route,
            )
            if not isinstance(response, BaseModel):
                raise CandidateGenerationError("invalid_provider_response")
            content = getattr(response, "speech", None)
            if not isinstance(content, str):
                raise CandidateGenerationError("invalid_provider_response")
            drafts.append(
                CandidateDraft(
                    content=content,
                    model_version=model_version,
                    generation_parameters={"candidate_index": index, "shared_context": True},
                )
            )
        return drafts
