import asyncio
from uuid import UUID, uuid4

import pytest

from packages.providers.base import ProviderResponseError
from packages.providers.router import RoutedProvider
from packages.reviews.generation import (
    CandidateGenerationError,
    CandidateOptionResponse,
    CandidateSetResponse,
    ProviderRouterReviewCandidateGenerator,
)


class FixtureProvider:
    name = "fixture-local"
    model_id = "fixture-qwen"


class QwenFixtureProvider:
    name = "external-openai"
    model_id = "r12c09-qwen35-9b"


class FixtureRouter:
    def __init__(self, provider=None) -> None:
        self.route = RoutedProvider(provider or FixtureProvider(), runtime_mode="local")
        self.trace_ids: list[str] = []
        self.messages: list[list[dict[str, str]]] = []
        self.template_kwargs: list[dict[str, object] | None] = []

    async def select(self) -> RoutedProvider:
        return self.route

    async def generate(self, messages, response_schema, trace_id, route=None, *, chat_template_kwargs=None):
        assert messages[0]["role"] == "system"
        assert response_schema is CandidateSetResponse
        assert route is self.route
        self.trace_ids.append(trace_id)
        self.messages.append(messages)
        self.template_kwargs.append(chat_template_kwargs)
        strategies = ("direct", "warm", "contextual", "alternative")
        return (
            CandidateSetResponse(
                candidates=[
                    CandidateOptionResponse(
                        strategy=strategy,
                        speech=f"第{index}条候选采用不同的回答角度。",
                    )
                    for index, strategy in enumerate(strategies, start=1)
                ]
            ),
            self.route,
        )


class InvalidResponseRouter(FixtureRouter):
    async def generate(self, messages, response_schema, trace_id, route=None):
        self.trace_ids.append(trace_id)
        raise ProviderResponseError("fixture invalid structured response")


def test_provider_router_generator_returns_four_candidates_from_one_model_call() -> None:
    router = FixtureRouter()
    generator = ProviderRouterReviewCandidateGenerator(router)

    drafts = asyncio.run(
        generator.generate(
            {"messages": [{"role": "system", "content": "persona"}, {"role": "user", "content": "question"}]},
            count=4,
            trace_id=str(uuid4()),
        )
    )

    assert len(drafts) == 4
    assert len(router.trace_ids) == 1
    assert {str(draft.trace_id) for draft in drafts} == set(router.trace_ids)
    assert all(isinstance(draft.trace_id, UUID) for draft in drafts)
    assert all(draft.model_version == "fixture-local:fixture-qwen" for draft in drafts)
    assert all(draft.provider_name == "fixture-local" for draft in drafts)
    assert all(draft.runtime_mode == "local" for draft in drafts)
    assert all(draft.duration_ms is not None for draft in drafts)
    assert all(draft.request_messages_sha256 for draft in drafts)
    assert "一次生成四条" in router.messages[0][0]["content"]
    assert "不得只换同义词" in router.messages[0][0]["content"]
    assert [draft.generation_parameters["candidate_strategy"] for draft in drafts] == [
        "direct",
        "warm",
        "contextual",
        "alternative",
    ]
    assert drafts[0].trace_payload["response_candidates"][0]["speech"] == drafts[0].content


def test_provider_response_failure_has_a_safe_attempt_trace() -> None:
    router = InvalidResponseRouter()
    generator = ProviderRouterReviewCandidateGenerator(router)

    with pytest.raises(CandidateGenerationError) as raised:
        asyncio.run(
            generator.generate(
                {"messages": [{"role": "system", "content": "persona"}, {"role": "user", "content": "question"}]},
                count=4,
                trace_id=str(uuid4()),
            )
        )

    error = raised.value
    assert error.code == "provider_invalid_response"
    assert error.trace_id is not None
    assert error.provider_name == "fixture-local"
    assert error.model_version == "fixture-local:fixture-qwen"
    assert error.candidate_index is None
    assert error.request_messages_sha256


def test_qwen_review_candidates_disable_internal_thinking_for_short_context() -> None:
    router = FixtureRouter(QwenFixtureProvider())
    generator = ProviderRouterReviewCandidateGenerator(router)

    drafts = asyncio.run(
        generator.generate(
            {"messages": [{"role": "system", "content": "persona"}, {"role": "user", "content": "question"}]},
            count=4,
            trace_id=str(uuid4()),
        )
    )

    assert len(drafts) == 4
    assert router.template_kwargs == [{"enable_thinking": False}]
    assert all(
        draft.generation_parameters["chat_template_kwargs"] == {"enable_thinking": False}
        for draft in drafts
    )


def test_candidate_strategy_uses_retrieved_knowledge_only_when_available() -> None:
    router = FixtureRouter()
    generator = ProviderRouterReviewCandidateGenerator(router)

    drafts = asyncio.run(
        generator.generate(
            {
                "messages": [
                    {"role": "system", "content": "persona"},
                    {"role": "user", "content": "question"},
                ],
                "knowledge_retrieval": {"status": "matched", "chunks": [{"chunk_id": "synthetic"}]},
            },
            count=4,
            trace_id=str(uuid4()),
        )
    )

    assert drafts[2].generation_parameters["candidate_strategy"] == "contextual"
    assert "指出检索资料中的依据" in router.messages[0][0]["content"]
