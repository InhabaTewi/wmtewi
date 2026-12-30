import math

from fastapi.testclient import TestClient

from apps.local_model_worker.r12c_embedding_service import DIMENSION, MODEL_ID, create_app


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
