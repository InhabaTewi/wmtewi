import json

import httpx
import pytest

from packages.providers.base import ProviderResponseError
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.schemas.chat import AgentResponse


@pytest.mark.asyncio
async def test_external_provider_completes_openai_compatible_chat() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://llm.example/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer secret"
        assert request.headers["x-trace-id"] == "trace-1"
        assert json.loads(request.content)["model"] == "test-model"
        assert "chat_template_kwargs" not in json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"speech":"pong"}'}}]})

    provider = ExternalOpenAIProvider(
        base_url="https://llm.example/v1",
        api_key="secret",
        model_id="test-model",
        transport=httpx.MockTransport(handler),
    )

    response = await provider.generate([{"role": "user", "content": "ping"}], AgentResponse, "trace-1")

    assert response.speech == "pong"


@pytest.mark.asyncio
async def test_external_provider_returns_safe_token_and_finish_metadata() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": '{"speech":"pong"}'}}],
                "usage": {"prompt_tokens": 23, "completion_tokens": 7},
            },
        )

    provider = ExternalOpenAIProvider(
        base_url="https://llm.example/v1",
        api_key="secret",
        model_id="test-model",
        transport=httpx.MockTransport(handler),
    )

    response, metadata = await provider.generate_with_chat_template_diagnostics(
        [{"role": "user", "content": "ping"}],
        AgentResponse,
        "trace-1",
        chat_template_kwargs={},
    )

    assert response.speech == "pong"
    assert metadata["prompt_tokens"] == 23
    assert metadata["completion_tokens"] == 7
    assert metadata["finish_reason"] == "stop"
    assert metadata["truncated"] is False
    assert len(metadata["response_sha256"]) == 64


@pytest.mark.asyncio
async def test_external_provider_records_vendor_identity_without_unsafe_values() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"x-request-id": "req_abc-123"},
            json={
                "id": "chatcmpl bad\nid", "model": "gpt-5.4-mini-2026-03-17",
                "choices": [{"finish_reason": "stop", "message": {"content": '{"speech":"pong"}'}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 9,
                          "completion_tokens_details": {"reasoning_tokens": 4}},
            },
        )

    provider = ExternalOpenAIProvider(base_url="https://llm.example/v1", api_key="secret", model_id="test-model",
                                      transport=httpx.MockTransport(handler))

    _, metadata = await provider.generate_with_chat_template_diagnostics(
        [{"role": "user", "content": "ping"}], AgentResponse, "trace-1", chat_template_kwargs={},
    )

    assert metadata["response_model"] == "gpt-5.4-mini-2026-03-17"
    assert metadata["provider_request_id"] == "req_abc-123"
    assert metadata["reasoning_tokens"] == 4
    assert "response_id" not in metadata


@pytest.mark.asyncio
async def test_external_provider_reports_truncated_invalid_json_without_response_content() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "length", "message": {"content": '{"speech":'}}],
                "usage": {"prompt_tokens": 31, "completion_tokens": 99},
            },
        )

    provider = ExternalOpenAIProvider(
        base_url="https://llm.example/v1",
        api_key="secret",
        model_id="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderResponseError) as raised:
        await provider.generate_with_chat_template_diagnostics(
            [{"role": "user", "content": "ping"}],
            AgentResponse,
            "trace-1",
            chat_template_kwargs={},
        )

    assert raised.value.diagnostic_code == "invalid_structured_json"
    assert raised.value.http_status == 200
    assert raised.value.response_metadata["completion_tokens"] == 99
    assert raised.value.response_metadata["finish_reason"] == "length"
    assert raised.value.response_metadata["truncated"] is True
    assert '{"speech":' not in str(raised.value)


@pytest.mark.asyncio
async def test_external_provider_passes_chat_template_kwargs_only_when_requested() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["chat_template_kwargs"] == {"enable_thinking": False}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"speech":"pong"}'}}]})

    provider = ExternalOpenAIProvider(
        base_url="https://llm.example/v1",
        api_key="secret",
        model_id="test-model",
        transport=httpx.MockTransport(handler),
    )

    response = await provider.generate_with_chat_template_kwargs(
        [{"role": "user", "content": "ping"}],
        AgentResponse,
        "trace-1",
        chat_template_kwargs={"enable_thinking": False},
    )

    assert response.speech == "pong"