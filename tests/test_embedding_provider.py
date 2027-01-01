import json

import httpx
import pytest
from sqlalchemy.orm import Session

from packages.embedding_contract import EMBEDDING_PRIORITY_HEADER, GTE_MODEL_ID
from packages.knowledge.embedding import ExternalOpenAIEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.providers.base import (
    ProviderAuthenticationError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def vector() -> list[float]:
    return [0.0] * 1536


@pytest.mark.asyncio
@pytest.mark.parametrize("model", [GTE_MODEL_ID, "external-embedding"])
async def test_query_priority_is_only_sent_for_gte_queries(model) -> None:
    markers = []

    def handler(request: httpx.Request) -> httpx.Response:
        markers.append(request.headers.get(EMBEDDING_PRIORITY_HEADER))
        return httpx.Response(200, json={"model": model, "data": [{"index": 0, "embedding": [1.0, *vector()[1:]]}]})

    provider = ExternalOpenAIEmbeddingProvider(base_url="https://embedding.example/v1", api_key="synthetic-key",
                                                model_id=model, transport=httpx.MockTransport(handler))
    try:
        with Session() as session:
            await KnowledgeService(session, provider).embed_query("synthetic lookup")
            await provider.aembed(["synthetic document"])
    finally:
        await provider.aclose()
    assert markers == ["query" if model == GTE_MODEL_ID else None, None]


@pytest.mark.asyncio
async def test_gte_rejects_out_of_order_batch_indices() -> None:
    normal = [1.0, *vector()[1:]]
    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1", api_key="synthetic-key", model_id=GTE_MODEL_ID,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
            "model": GTE_MODEL_ID,
            "data": [{"index": 1, "embedding": normal}, {"index": 0, "embedding": normal}],
        })),
    )
    try:
        with pytest.raises(ProviderResponseError, match="batch order"):
            await provider.aembed(["one", "two"])
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_uses_independent_endpoint_key_and_validates_vectors() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://embedding.example/v1/embeddings"
        assert request.headers["authorization"] == "Bearer embedding-secret"
        return httpx.Response(200, json={"data": [{"embedding": vector()}]})

    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
        transport=httpx.MockTransport(handler),
    )

    assert len((await provider.aembed(["text"]))[0]) == 1536
    await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error_type"),
    [(401, ProviderAuthenticationError), (429, ProviderRateLimitError), (500, ProviderUnavailableError), (504, ProviderTimeoutError)],
)
async def test_embedding_provider_maps_http_errors(status_code, error_type) -> None:
    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
        max_retries=0,
        transport=httpx.MockTransport(lambda request: httpx.Response(status_code)),
    )

    with pytest.raises(error_type):
        await provider.aembed(["text"])
    await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"data": []},
        {"data": [{"embedding": [0.0]}]},
        {"data": [{"embedding": [float("nan")] * 1536}]},
    ],
)
async def test_embedding_provider_rejects_invalid_response(payload) -> None:
    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    content=(
                        '{"data":[{"embedding":[' + ",".join(["NaN"] * 1536) + "]}]}"
                        if payload == {"data": [{"embedding": [float("nan")] * 1536}]}
                        else json.dumps(payload)
                    ),
                    headers={"content-type": "application/json"},
                )
            ),
    )

    with pytest.raises(ProviderResponseError):
        await provider.aembed(["text"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_readiness_checks_model_and_real_inference() -> None:
    calls: list[tuple[str, dict | None]] = []
    inference_attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal inference_attempts
        payload = json.loads(request.content) if request.content else None
        calls.append((request.url.path, payload))
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "embedding-model"}]})
        inference_attempts += 1
        if payload["input"] == ["R12-C readiness probe"] and inference_attempts == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": [{"embedding": vector()}]})

    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
        transport=httpx.MockTransport(handler),
    )

    status = await provider.health_status()

    assert status.state == "healthy"
    assert inference_attempts == 2
    assert calls == [
        ("/v1/models", None),
        (
            "/v1/embeddings",
            {
                "model": "embedding-model",
                "input": ["R12-C readiness probe"],
                "dimensions": 1536,
            },
        ),
        (
            "/v1/embeddings",
            {
                "model": "embedding-model",
                "input": ["R12-C readiness probe"],
                "dimensions": 1536,
            },
        ),
    ]
    assert len(await provider.aembed(["text"])) == 1
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_readiness_rejects_unlisted_model_without_inference() -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"data": [{"id": "different-model"}]})

    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
        transport=httpx.MockTransport(handler),
    )

    status = await provider.health_status()

    assert status.state == "unavailable"
    assert calls == ["/v1/models"]
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_readiness_rejects_invalid_inference_vector() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "embedding-model"}]})
        return httpx.Response(200, json={"data": [{"embedding": [0.0]}]})

    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
        transport=httpx.MockTransport(handler),
    )

    status = await provider.health_status()

    assert status.state == "unavailable"
    assert status.detail == "inference response invalid"
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_readiness_rejects_mismatched_response_model() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "embedding-model"}]})
        return httpx.Response(
            200,
            json={"model": "different-model", "data": [{"embedding": vector()}]},
        )

    provider = ExternalOpenAIEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="embedding-secret",
        model_id="embedding-model",
        transport=httpx.MockTransport(handler),
    )

    status = await provider.health_status()

    assert status.state == "unavailable"
    assert status.detail == "inference response invalid"
    await provider.aclose()