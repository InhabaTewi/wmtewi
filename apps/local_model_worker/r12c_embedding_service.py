"""Loopback-only R12-C embedding service for the pinned GTE model."""

import argparse
import hashlib
import hmac
import logging
import math
import os
import socket
import subprocess
import threading
from pathlib import Path
from typing import Protocol

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from scripts.windows_worker_heartbeat import SingleInstanceLock

MODEL_ID = "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
DIMENSION = 1536
ASSET_HASHES = {
    "config.json": "6be8440493f63c39e989842d4747127a71b1d680839af44dc105245e06a333d1",
    "modeling_qwen.py": "99ba535c53fb52c61067ddbc7f70e0b877ec3a2aa53bd89a559432a3efc7f0a7",
    "tokenization_qwen.py": "e15b8ea81d39b3dda3acf751b4a00a7dabbf9f687e026608c06b3849925e3169",
    "tokenizer_config.json": "d1b4928d0e7e7c1881a23eb235f6081d6d9db3d67f6ce5272f571feaf12fd944",
    "special_tokens_map.json": "daf48284de8f4779b1dbf20963a68180002fba2a34a5da72292380c5d9fb6af2",
    "tokenizer.json": "f7c9b2dba4a296b1aa76c16a34b8225c0c118978400d4bb66bff0902d702f5b8",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
    "model.safetensors.index.json": "6ed4fc9a5fed84fc2401db6223b1f673eb2e0c01597660d67eddf63b525fbc97",
    "added_tokens.json": "6a475432c61f8d6154d10d28c37671a36e5717daf3d15002a988968fee54a500",
    "model-00001-of-00002.safetensors": "0842014813f9ecd814eac671e2577d84281cd02d74f70436583c044fac724072",
    "model-00002-of-00002.safetensors": "661830fd8d0426f38747a747ec37cbdc05466331790dcf7b83e12a0e000ce0cc",
}


class EmbeddingRequest(BaseModel):
    model: str
    input: str | list[str]
    dimensions: int | None = None


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class EmbeddingEngine:
    def __init__(self, model_directory: Path) -> None:
        self.model_directory = model_directory
        self._lock = threading.Lock()
        self._model = None
        self._tokenizer = None
        self._torch = None

    def load(self) -> None:
        if self._model is not None:
            raise RuntimeError("EMBEDDING_ALREADY_LOADED")
        for name, expected in ASSET_HASHES.items():
            path = self.model_directory / name
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != expected:
                raise RuntimeError(f"EMBEDDING_ASSET_HASH_MISMATCH:{name}")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        import torch
        from transformers import AutoModel, AutoTokenizer

        free = int(subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            text=True, timeout=10,
        ).splitlines()[0].strip())
        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported() or free < 8192:
            raise RuntimeError("EMBEDDING_GPU_UNAVAILABLE_OR_LOW_MEMORY")
        torch.cuda.set_per_process_memory_fraction(0.20, 0)
        tokenizer = AutoTokenizer.from_pretrained(self.model_directory, trust_remote_code=True, local_files_only=True)
        model = AutoModel.from_pretrained(
            self.model_directory, trust_remote_code=True, local_files_only=True,
            torch_dtype=torch.bfloat16, attn_implementation="eager",
        ).to("cuda").eval()
        self._torch, self._tokenizer, self._model = torch, tokenizer, model
        probe = self.embed(["ready probe"])[0]
        gpu_processes = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],
            text=True, timeout=10,
        ).splitlines()
        if (
            next(model.parameters()).device.type != "cuda" or str(os.getpid()) not in [pid.strip() for pid in gpu_processes]
            or len(probe) != DIMENSION or not all(math.isfinite(value) for value in probe)
        ):
            raise RuntimeError("EMBEDDING_GPU_PROBE_FAILED")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None or self._tokenizer is None or self._torch is None:
            raise RuntimeError("EMBEDDING_NOT_LOADED")
        torch = self._torch
        with self._lock, torch.inference_mode():
            inputs = self._tokenizer(texts, max_length=512, padding=True, truncation=True, return_tensors="pt")
            inputs = {key: value.to("cuda") for key, value in inputs.items()}
            hidden = self._model(**inputs).last_hidden_state
            mask = inputs["attention_mask"]
            if bool((mask[:, -1].sum() == mask.shape[0]).item()):
                pooled = hidden[:, -1]
            else:
                indices = mask.sum(dim=1) - 1
                pooled = hidden[torch.arange(hidden.shape[0], device="cuda"), indices]
            return torch.nn.functional.normalize(pooled.float(), p=2, dim=1).cpu().tolist()


def create_app(engine: EmbeddingProvider, api_key: str) -> FastAPI:
    if len(api_key) < 32:
        raise ValueError("An embedding API key of at least 32 characters is required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def authorize(authorization: str | None = Header(default=None)) -> None:
        prefix = "Bearer "
        if authorization is None or not authorization.startswith(prefix) or not hmac.compare_digest(
            authorization[len(prefix):], api_key
        ):
            raise HTTPException(status_code=401, detail="Unauthorized")

    @app.get("/v1/models", dependencies=[Depends(authorize)])
    def models() -> dict:
        return {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]}

    @app.post("/v1/embeddings", dependencies=[Depends(authorize)])
    def embeddings(request: EmbeddingRequest) -> dict:
        texts = [request.input] if isinstance(request.input, str) else request.input
        if (
            request.model != MODEL_ID or request.dimensions not in (None, DIMENSION)
            or not texts or len(texts) > 8
            or any(not text.strip() or len(text) > 8192 for text in texts)
        ):
            raise HTTPException(status_code=400, detail="Invalid embedding request")
        try:
            vectors = engine.embed(texts)
        except RuntimeError as exc:
            logging.error("Embedding inference failed: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Embedding inference unavailable") from exc
        if len(vectors) != len(texts) or any(
            len(vector) != DIMENSION or any(not math.isfinite(value) for value in vector)
            for vector in vectors
        ):
            logging.error("Embedding inference returned invalid vectors")
            raise HTTPException(status_code=503, detail="Embedding inference unavailable")
        return {
            "object": "list", "model": MODEL_ID,
            "data": [{"object": "embedding", "index": index, "embedding": vector} for index, vector in enumerate(vectors)],
        }

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-directory", type=Path, required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument("--port", type=int, default=25110)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise ValueError("Port must be between 1024 and 65535")
    _require_private_directory(args.api_key_file.parent)
    _require_private_file(args.api_key_file)
    key = args.api_key_file.read_text(encoding="utf-8").strip()
    if len(key) < 32:
        raise ValueError("An embedding API key of at least 32 characters is required")
    lock_path = args.api_key_file.parent / "embedding-service.lock"
    if lock_path.is_symlink():
        raise ValueError("Embedding lock must not be a symlink")
    if lock_path.exists():
        _require_private_file(lock_path)
    lock = SingleInstanceLock(lock_path)
    if not lock.acquire():
        raise RuntimeError("EMBEDDING_SERVICE_ALREADY_RUNNING")
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", args.port))
        engine = EmbeddingEngine(args.model_directory)
        engine.load()
        import uvicorn

        uvicorn.run(create_app(engine, key), host="127.0.0.1", port=args.port, access_log=False)
    finally:
        lock.release()


if __name__ == "__main__":
    main()
