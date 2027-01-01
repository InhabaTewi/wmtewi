import asyncio
import math
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.local_model_worker.r12c_embedding_service import (
    DIMENSION,
    MODEL_ID,
    EmbeddingEngine,
    create_app,
    pack_background_batches,
)
from packages.embedding_contract import EMBEDDING_PRIORITY_HEADER


KEY = "test-key-not-a-real-credential-12345678"


class Engine:
    def embed(self, texts):
        return [[1.0] + [0.0] * (DIMENSION - 1) for _ in texts]


def test_embedding_requires_authentication_and_supports_batch():
    client = TestClient(create_app(Engine(), KEY))
    payload = {"model": MODEL_ID, "input": ["synthetic one", "synthetic two"], "dimensions": DIMENSION}
    assert client.post("/v1/embeddings", json=payload).status_code == 401
    headers = {"Authorization": f"Bearer {KEY}"}
    assert client.get("/v1/models", headers=headers).json()["data"][0]["id"] == MODEL_ID
    response = client.post("/v1/embeddings", headers=headers, json=payload)
    assert response.status_code == 200
    assert [row["index"] for row in response.json()["data"]] == [0, 1]
    assert all(len(row["embedding"]) == DIMENSION for row in response.json()["data"])


def test_embedding_rejects_unsupported_or_unsafe_requests():
    client = TestClient(create_app(Engine(), KEY))
    headers = {"Authorization": f"Bearer {KEY}"}
    for payload in [
        {"model": "other", "input": "text"},
        {"model": MODEL_ID, "input": "text", "dimensions": 512},
        {"model": MODEL_ID, "input": []},
        {"model": MODEL_ID, "input": ["text"] * 9},
        {"model": MODEL_ID, "input": " "},
    ]:
        assert client.post("/v1/embeddings", headers=headers, json=payload).status_code == 400


def test_embedding_does_not_report_invalid_or_faulted_vectors_as_success():
    class Faulted:
        def embed(self, texts):
            raise RuntimeError("sensitive detail")

    class Invalid:
        def embed(self, texts):
            return [[math.nan] * DIMENSION]

    headers = {"Authorization": f"Bearer {KEY}"}
    for engine in [Faulted(), Invalid()]:
        client = TestClient(create_app(engine, KEY), raise_server_exceptions=False)
        response = client.post("/v1/embeddings", headers=headers, json={"model": MODEL_ID, "input": "text"})
        assert response.status_code == 503
        assert "sensitive detail" not in response.text


class SlicedEngine(EmbeddingEngine):
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.order = []
        self.index_widths = []

    def background_batches(self, texts, timings):
        return pack_background_batches(texts, [350 if text.startswith("long") else 20 for text in texts])

    def embed_timed(self, texts, timings, *, padded_width=None):
        self.order.extend(texts)
        if padded_width is not None:
            self.index_widths.append((tuple(texts), padded_width))
        if texts[0] == "long first":
            self.started.set()
            if not self.release.wait(5):
                raise RuntimeError("Blocked acceptance fixture")
        return [[float(len(text))] + [0.0] * (DIMENSION - 1) for text in texts]


@pytest.mark.asyncio
async def test_cpu_index_yields_at_token_boundaries_and_preserves_order_under_query_bursts():
    engine = SlicedEngine()
    async with httpx.AsyncClient(
        base_url="http://local.test", headers={"Authorization": f"Bearer {KEY}"},
        transport=httpx.ASGITransport(app=create_app(engine, KEY, max_queue=8, device="cpu")),
    ) as client:
        def request(text, *, query=False):
            return client.post("/v1/embeddings", json={"model": MODEL_ID, "input": text},
                               headers={EMBEDDING_PRIORITY_HEADER: "query"} if query else None)

        async def wait_queued(count):
            async with asyncio.timeout(2):
                while (await client.get("/v1/status")).json()["queued_requests"] != count:
                    await asyncio.sleep(.01)

        index = asyncio.create_task(request(["long first", "long second", "tiny"]))
        tasks = [index]
        try:
            assert await asyncio.to_thread(engine.started.wait, 2)
            tasks.append(asyncio.create_task(request("other index")))
            await wait_queued(1)
            for i in range(6):
                tasks.append(asyncio.create_task(request(f"query {i}", query=True)))
                await wait_queued(i + 2)
        finally:
            engine.release.set()
            results = await asyncio.gather(*tasks)
        assert all(response.status_code == 200 for response in results)
        assert engine.order == ["long first", "query 0", "query 1", "query 2", "query 3", "other index",
                                "query 4", "query 5", "long second", "tiny"]
        assert [(item["index"], item["embedding"][0]) for item in index.result().json()["data"]] == [
            (0, 10.0), (1, 11.0), (2, 4.0),
        ]
        assert engine.index_widths == [(("long first",), 350), (("long second",), 350), (("tiny",), 350)]
        assert "residual;dur=" in results[2].headers["Server-Timing"]


@pytest.mark.asyncio
async def test_timed_out_cpu_index_never_starts_another_slice():
    engine = SlicedEngine()
    async with httpx.AsyncClient(
        base_url="http://local.test", headers={"Authorization": f"Bearer {KEY}"},
        transport=httpx.ASGITransport(app=create_app(engine, KEY, device="cpu", request_timeout=.05)),
    ) as client:
        payload = {"model": MODEL_ID, "input": ["long first", "long second"]}
        task = asyncio.create_task(client.post("/v1/embeddings", json=payload))
        try:
            assert await asyncio.to_thread(engine.started.wait, 2)
            assert (await task).status_code == 504
        finally:
            engine.release.set()
        async with asyncio.timeout(2):
            while (await client.get("/v1/status")).json()["active_requests"]:
                await asyncio.sleep(.01)
        assert (await client.post("/v1/embeddings", json={"model": MODEL_ID, "input": "next query"})).status_code == 200
        assert engine.order == ["long first", "next query"]


@pytest.mark.asyncio
async def test_timeout_does_not_release_capacity_until_inference_actually_exits():
    started = threading.Event()
    release = threading.Event()

    class SlowEngine(Engine):
        def embed(self, texts):
            started.set()
            if not release.wait(3):
                raise RuntimeError("Test inference did not drain")
            return super().embed(texts)

    async with httpx.AsyncClient(
        base_url="http://local.test", headers={"Authorization": f"Bearer {KEY}"},
        transport=httpx.ASGITransport(app=create_app(SlowEngine(), KEY, max_queue=0, request_timeout=.05)),
    ) as client:
        payload = {"model": MODEL_ID, "input": "synthetic input"}
        task = asyncio.create_task(client.post("/v1/embeddings", json=payload))
        try:
            assert await asyncio.to_thread(started.wait, 2)
            assert (await task).status_code == 504
            assert (await client.post("/v1/embeddings", json=payload)).status_code == 429
            assert (await client.get("/v1/status")).json()["active_requests"] == 1
        finally:
            release.set()
        async with asyncio.timeout(2):
            while (await client.get("/v1/status")).json()["active_requests"] or (
                await client.get("/v1/status")
            ).json()["completed"] == 0:
                await asyncio.sleep(.01)
        assert (await client.post("/v1/embeddings", json=payload)).status_code == 200


@pytest.mark.asyncio
async def test_query_reserves_queue_capacity_and_passes_waiting_indexing():
    started = threading.Event()
    release = threading.Event()
    order = []

    class BlockingEngine(Engine):
        def embed(self, texts):
            order.append(texts[0])
            if texts == ["active batch"]:
                started.set()
                if not release.wait(5):
                    raise RuntimeError("Blocked acceptance fixture")
            return super().embed(texts)

    async with httpx.AsyncClient(
        base_url="http://local.test", headers={"Authorization": f"Bearer {KEY}"},
        transport=httpx.ASGITransport(app=create_app(BlockingEngine(), KEY, max_queue=2)),
    ) as client:
        def request(text, *, query=False):
            return client.post("/v1/embeddings", json={"model": MODEL_ID, "input": text},
                               headers={EMBEDDING_PRIORITY_HEADER: "query"} if query else None)

        async def wait_queued(count):
            async with asyncio.timeout(2):
                while (await client.get("/v1/status")).json()["queued_requests"] != count:
                    await asyncio.sleep(.01)

        tasks = [asyncio.create_task(request("active batch"))]
        try:
            assert await asyncio.to_thread(started.wait, 2)
            tasks.append(asyncio.create_task(request("waiting batch")))
            await wait_queued(1)
            assert (await request("extra batch")).status_code == 429
            tasks.append(asyncio.create_task(request("interactive query", query=True)))
            await wait_queued(2)
        finally:
            release.set()
            results = await asyncio.gather(*tasks)
        assert [response.status_code for response in results] == [200, 200, 200]
        assert order == ["active batch", "interactive query", "waiting batch"]
