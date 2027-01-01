"""Loopback-only R12-C embedding service for the pinned GTE model."""

import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from apps.local_model_worker.private_file import PrivateSingleInstanceLock, open_private
from packages.embedding_contract import DEFAULT_EMBEDDING_DIMENSION, EMBEDDING_PRIORITY_HEADER, GTE_MODEL_ID

if TYPE_CHECKING:
    import uvicorn

MODEL_ID = GTE_MODEL_ID
DIMENSION = DEFAULT_EMBEDDING_DIMENSION
MAX_BODY_BYTES = 8 * 8192 * 12 + 1024
RATE_BURST = 8
REQUESTS_PER_SECOND = 40
BODY_TIMEOUT_SECONDS = 5
MODEL_TOKEN_LIMIT = 512
CPU_BACKGROUND_TOKEN_LIMIT = 384
MAX_QUERY_BURST = 4
MAINTENANCE_FILE = "r12c21-embedding-maintenance.stop"
INFERENCE_FAILURE_WINDOW_SECONDS = 120.0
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


def asset_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class EmbeddingRequest(BaseModel):
    model: str
    input: str | list[str]
    dimensions: int | None = None


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class ShutdownServer(Protocol):
    should_exit: bool


def _register_managed_service(identity_directory: Path, model_instance_id: str) -> None:
    supervisor_instance_id = os.environ.get("R12C_MANAGER_SUPERVISOR_INSTANCE_ID")
    generation = os.environ.get("R12C_MANAGER_GENERATION")
    if supervisor_instance_id is None and generation is None:
        return
    for value in (model_instance_id, supervisor_instance_id, generation):
        try:
            if not isinstance(value, str) or uuid.UUID(value).hex != value:
                raise ValueError("EMBEDDING_SERVICE_REGISTRATION_INVALID")
        except (ValueError, AttributeError) as exc:
            raise ValueError("EMBEDDING_SERVICE_REGISTRATION_INVALID") from exc
    from apps.local_model_worker.gpu_gte_adapter import windows_process_identity
    from apps.local_model_worker.gpu_supervisor_control import SupervisorClient, SupervisorIdentity

    raw_identity = os.environ.get("R12C_MANAGER_SUPERVISOR_IDENTITY")
    if raw_identity is None:
        raise ValueError("EMBEDDING_SERVICE_SUPERVISOR_IDENTITY_MISSING")
    try:
        supervisor = SupervisorIdentity(**json.loads(raw_identity))
    except (TypeError, ValueError) as exc:
        raise ValueError("EMBEDDING_SERVICE_SUPERVISOR_IDENTITY_INVALID") from exc
    if supervisor.instance_id != supervisor_instance_id or supervisor.generation != generation:
        raise ValueError("EMBEDDING_SERVICE_SUPERVISOR_IDENTITY_MISMATCH")

    _require_private_directory(identity_directory)
    pid = os.getpid()
    image, created = windows_process_identity(pid)
    path = identity_directory / f"r12c21-embedding-service-{model_instance_id}.json"
    record = {"model_instance_id": model_instance_id, "supervisor_instance_id": supervisor_instance_id,
              "generation": generation, "pid": pid, "image": image, "created": created,
              "launcher_pid": pid, "registered_utc": datetime.now(UTC).isoformat()}
    temporary = identity_directory / f".svc-{uuid.uuid4().hex}.tmp"
    created_temporary = False
    try:
        with open_private(temporary, "x", encoding="utf-8") as stream:
            created_temporary = True
            stream.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        _require_private_file(temporary)
        os.link(temporary, path)
    finally:
        if created_temporary:
            temporary.unlink()
    _require_private_file(path)
    client = SupervisorClient(supervisor)
    deadline = time.monotonic() + 30
    while True:
        response = client.request("REGISTER_SERVICE", registration=record)
        if response.get("ok") is True:
            break
        if response.get("error") != "REGISTRATION_PENDING" or time.monotonic() >= deadline:
            raise RuntimeError("EMBEDDING_SERVICE_REGISTRATION_UNCONFIRMED:" + str(response.get("error")))
        time.sleep(0.05)


class StartupProgress:
    def __init__(self, identity_directory: Path | None = None, instance_id: str | None = None,
                 stop_requested: threading.Event | None = None) -> None:
        self.instance_id = instance_id
        self.stop_requested = stop_requested
        self._lock = threading.Lock()
        self.path = (identity_directory / f"r12c21-embedding-startup-{instance_id}.jsonl"
                     if identity_directory is not None and instance_id is not None else None)
        self.started = time.monotonic()
        self.last_completed = "NONE"
        if self.path is not None:
            with open_private(self.path, "x", encoding="utf-8"):
                pass

    def emit(self, event: str, **resources: int) -> None:
        with self._lock:
            if event.endswith(("_DONE", "_READY")):
                self.last_completed = event
            record = {
                "event": event, "time_utc": datetime.now(UTC).isoformat(), "pid": os.getpid(),
                "instance_id": self.instance_id, "elapsed_ms": round((time.monotonic() - self.started) * 1000),
                "last_completed": self.last_completed, **resources,
            }
            text = json.dumps(record, ensure_ascii=True)
            print(text, flush=True)
            if self.path is not None:
                with open_private(self.path, "a", encoding="utf-8") as output:
                    output.write(text + "\n")
        if event.endswith("_START") and self.stop_requested is not None and self.stop_requested.is_set():
            raise RuntimeError("EMBEDDING_STOP_REQUESTED_DURING_STARTUP")


def _startup_logging_server(config: "uvicorn.Config", progress: StartupProgress,
                            lifecycle: "EmbeddingLifecycle | None" = None) -> "uvicorn.Server":
    import uvicorn

    class StartupLoggingServer(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets=sockets)
            if self.started:
                if lifecycle is not None:
                    lifecycle.http_ready()
                progress.emit("HTTP_BIND_READY")

    return StartupLoggingServer(config)


class EmbeddingLifecycle:
    def __init__(self, maintenance_file: Path | None = None, *, warmup_required: bool = False) -> None:
        self.maintenance_file = maintenance_file
        self._condition = threading.Condition()
        self._active = 0
        self._supervisor_lost = False
        self.stop_requested = threading.Event()
        self._model_ready = False
        self._http_ready = False
        self._warmup_required = warmup_required
        self._last_inference = "UNKNOWN"
        self._failures: deque[float] = deque(maxlen=3)

    def _maintenance_marker(self) -> bool:
        if self.maintenance_file is None:
            return False
        try:
            info = self.maintenance_file.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("EMBEDDING_MAINTENANCE_MARKER_INVALID")
        return True

    def _maintenance(self) -> bool:
        marker_present = self._maintenance_marker()
        return self._supervisor_lost or self._warmup_required or marker_present

    def maintenance_marker_present(self) -> bool:
        with self._condition:
            return self._maintenance_marker()

    def status(self) -> dict[str, bool | int | str]:
        with self._condition:
            maintenance = self._maintenance()
            while self._failures and time.monotonic() - self._failures[0] > INFERENCE_FAILURE_WINDOW_SECONDS:
                self._failures.popleft()
            if self._supervisor_lost:
                state = "DRAINING" if self._active else "STOPPING"
            elif maintenance:
                state = "DRAINING" if self._active else "MAINTENANCE"
            else:
                state = "HTTP_READY" if self._http_ready else "STARTING"
            return {"maintenance": maintenance, "active_requests": self._active, "state": state,
                    "model_ready": self._model_ready, "last_inference": self._last_inference,
                    "recent_inference_failures": len(self._failures), "warmup_pending": self._warmup_required}

    def model_ready(self, *, warmed: bool = False) -> None:
        with self._condition:
            self._model_ready = True
            if warmed:
                self._last_inference = "PASS"

    def http_ready(self) -> None:
        with self._condition:
            self._http_ready = True

    def begin(self) -> bool:
        with self._condition:
            if self._maintenance():
                return False
            self._active += 1
            return True

    def begin_probe(self) -> bool:
        with self._condition:
            if (self._supervisor_lost or not self._warmup_required or self._active != 0
                    or not self._maintenance_marker()):
                return False
            self._active += 1
            return True

    def complete_warmup(self) -> bool:
        with self._condition:
            if (self._supervisor_lost or not self._warmup_required or self._active != 0
                    or self._last_inference != "PASS" or not self._maintenance_marker()):
                return False
            self._warmup_required = False
            return True

    def finish(self, success: bool | None = None) -> None:
        with self._condition:
            if success is not None:
                self._last_inference = "PASS" if success else "FAIL"
                if success:
                    self._failures.clear()
                else:
                    self._failures.append(time.monotonic())
            self._active -= 1
            self._condition.notify_all()

    def supervisor_lost(self) -> None:
        with self._condition:
            self._supervisor_lost = True
            self.stop_requested.set()
            self._condition.notify_all()

    def wait_drained(self, timeout: float) -> bool:
        with self._condition:
            return self._condition.wait_for(lambda: self._active == 0, timeout=timeout)


class EmbeddingEngine:
    def __init__(self, model_directory: Path, progress: StartupProgress | None = None, *,
                 device: Literal["cuda", "cpu"] = "cuda", cpu_threads: int = 4) -> None:
        self.model_directory = model_directory
        self.progress = progress or StartupProgress()
        self.device = device
        self.cpu_threads = cpu_threads
        self._lock = threading.Lock()
        self._model = None
        self._tokenizer = None
        self._torch = None

    def load(self) -> None:
        if self._model is not None:
            raise RuntimeError("EMBEDDING_ALREADY_LOADED")
        self.progress.emit("ASSET_VERIFY_START")
        for name, expected in ASSET_HASHES.items():
            path = self.model_directory / name
            if asset_sha256(path) != expected:
                raise RuntimeError(f"EMBEDDING_ASSET_HASH_MISMATCH:{name}")
        self.progress.emit("ASSET_VERIFY_DONE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        self.progress.emit("TORCH_IMPORT_START")
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.progress.emit("TORCH_IMPORT_DONE")

        if self.device == "cuda":
            self.progress.emit("GPU_CHECK_START")
            free = int(subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                text=True, timeout=10,
            ).splitlines()[0].strip())
            if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported() or free < 8192:
                raise RuntimeError("EMBEDDING_GPU_UNAVAILABLE_OR_LOW_MEMORY")
            torch.cuda.set_per_process_memory_fraction(0.20, 0)
            self.progress.emit("GPU_CHECK_DONE", gpu_free_mib=free)
        else:
            torch.set_num_threads(self.cpu_threads)
        self.progress.emit("TOKENIZER_LOAD_START")
        tokenizer = AutoTokenizer.from_pretrained(self.model_directory, trust_remote_code=True, local_files_only=True)
        self.progress.emit("TOKENIZER_LOAD_DONE")
        self.progress.emit("MODEL_LOAD_START")
        model = AutoModel.from_pretrained(
            self.model_directory, trust_remote_code=True, local_files_only=True,
            torch_dtype=torch.bfloat16, attn_implementation="eager",
        )
        self.progress.emit("MODEL_LOAD_DONE")
        if self.device == "cuda":
            self.progress.emit("CUDA_TRANSFER_START")
            model = model.to("cuda")
            self.progress.emit("CUDA_TRANSFER_DONE", cuda_allocated_bytes=torch.cuda.memory_allocated(),
                               cuda_reserved_bytes=torch.cuda.memory_reserved())
        model.eval()
        self._torch, self._tokenizer, self._model = torch, tokenizer, model
        self.progress.emit("EMBEDDING_PROBE_START")
        probe = self.embed(["ready probe"])[0]
        if len(probe) != DIMENSION or not all(math.isfinite(value) for value in probe) or not any(probe):
            raise RuntimeError("EMBEDDING_MODEL_PROBE_FAILED")
        if self.device == "cuda":
            self.progress.emit("EMBEDDING_PROBE_DONE", cuda_allocated_bytes=torch.cuda.memory_allocated(),
                               cuda_reserved_bytes=torch.cuda.memory_reserved())
            self.progress.emit("GPU_PID_VERIFY_START")
            gpu_processes = subprocess.check_output(
                ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],
                text=True, timeout=10,
            ).splitlines()
            if next(model.parameters()).device.type != "cuda" or str(os.getpid()) not in [
                pid.strip() for pid in gpu_processes
            ]:
                raise RuntimeError("EMBEDDING_GPU_PROBE_FAILED")
            self.progress.emit("GPU_PID_VERIFY_DONE")
        else:
            self.progress.emit("EMBEDDING_PROBE_DONE")

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.embed_timed(texts, {})

    def background_batches(self, texts: list[str], timings: dict[str, float]) -> tuple[list[list[str]], int]:
        if self._tokenizer is None:
            raise RuntimeError("EMBEDDING_NOT_LOADED")
        start = time.perf_counter()
        lengths = self._tokenizer(texts, max_length=MODEL_TOKEN_LIMIT, truncation=True)["input_ids"]
        timings["tokenization"] = time.perf_counter() - start
        return pack_background_batches(texts, [len(tokens) for tokens in lengths])

    def embed_timed(
        self, texts: list[str], timings: dict[str, float], *, padded_width: int | None = None,
    ) -> list[list[float]]:
        if self._model is None or self._tokenizer is None or self._torch is None:
            raise RuntimeError("EMBEDDING_NOT_LOADED")
        torch = self._torch
        with self._lock, torch.inference_mode():
            start = time.perf_counter()
            inputs = self._tokenizer(
                texts, max_length=padded_width or MODEL_TOKEN_LIMIT,
                padding="max_length" if padded_width else True, truncation=True, return_tensors="pt",
            )
            inputs = {key: value.to(self.device) for key, value in inputs.items()}
            forward_start = time.perf_counter()
            timings["tokenization"] = timings.get("tokenization", 0) + forward_start - start
            # Full-sequence embeddings never reuse the decoder's generation cache.
            hidden = self._model(**inputs, use_cache=False).last_hidden_state
            if self.device == "cuda":
                torch.cuda.synchronize()
            normalize_start = time.perf_counter()
            timings["forward"] = timings.get("forward", 0) + normalize_start - forward_start
            mask = inputs["attention_mask"]
            if bool((mask[:, -1].sum() == mask.shape[0]).item()):
                pooled = hidden[:, -1]
            else:
                indices = mask.sum(dim=1) - 1
                pooled = hidden[torch.arange(hidden.shape[0], device=self.device), indices]
            vectors = torch.nn.functional.normalize(pooled.float(), p=2, dim=1).cpu().tolist()
            timings["normalize"] = timings.get("normalize", 0) + time.perf_counter() - normalize_start
            return vectors


def pack_background_batches(texts: list[str], lengths: list[int]) -> tuple[list[list[str]], int]:
    # Keep the original padding width so the pinned model sees the same token positions.
    width = max(lengths)
    rows = max(1, CPU_BACKGROUND_TOKEN_LIMIT // width)
    return [texts[start:start + rows] for start in range(0, len(texts), rows)], width


def create_app(
    engine: EmbeddingProvider, api_key: str, lifecycle: EmbeddingLifecycle | None = None,
    instance_id: str | None = None, probe_key: str | None = None,
    *, max_queue: int = 4, request_timeout: float = 20, device: str = "cuda",
) -> FastAPI:
    if len(api_key) < 32:
        raise ValueError("An embedding API key of at least 32 characters is required")
    if probe_key is not None and (len(probe_key) < 32 or hmac.compare_digest(probe_key, api_key)):
        raise ValueError("A distinct embedding probe key of at least 32 characters is required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lifecycle = lifecycle or EmbeddingLifecycle()
    slot_in_use = False
    foreground: deque[asyncio.Future[None]] = deque()
    background: deque[asyncio.Future[None]] = deque()
    query_burst = 0
    active_batch: asyncio.Task[list[list[float]]] | None = None
    pending = 0
    requests = {"completed": 0, "failed": 0, "overloaded": 0, "timed_out": 0, "rate_limited": 0}
    credit = float(RATE_BURST)
    updated = time.monotonic()

    def release_slot() -> None:
        nonlocal slot_in_use, query_burst
        lanes = (
            (background, foreground)
            if device == "cpu" and query_burst >= MAX_QUERY_BURST else (foreground, background)
        )
        for queue in lanes:
            while queue:
                waiter = queue.popleft()
                if not waiter.done():
                    query_burst = query_burst + 1 if queue is foreground and background else 0
                    waiter.set_result(None)
                    return
        slot_in_use = False
        query_burst = 0

    async def acquire_slot(is_query: bool) -> None:
        nonlocal slot_in_use
        if not slot_in_use:
            slot_in_use = True
            return
        queue = foreground if is_query else background
        waiter = asyncio.get_running_loop().create_future()
        queue.append(waiter)
        try:
            await waiter
        except asyncio.CancelledError:
            if waiter.cancelled():
                if waiter in queue:
                    queue.remove(waiter)
            else:
                release_slot()
            raise

    async def authorize(authorization: str | None = Header(default=None)) -> None:
        prefix = "Bearer "
        if authorization is None or not authorization.startswith(prefix) or not hmac.compare_digest(
            authorization[len(prefix):], api_key
        ):
            raise HTTPException(status_code=401, detail="Unauthorized")

    @app.get("/v1/models", dependencies=[Depends(authorize)])
    async def models() -> dict:
        return {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]}

    @app.get("/v1/status", dependencies=[Depends(authorize)])
    async def status() -> dict[str, bool | int | str | None]:
        try:
            return {**lifecycle.status(), "instance_id": instance_id, "device": device, "dimensions": DIMENSION,
                    "queued_requests": max(0, pending - 1), "queue_capacity": max_queue, **requests}
        except (OSError, ValueError) as exc:
            logging.error("Embedding maintenance status unavailable: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Embedding maintenance status unavailable") from exc

    def run_embedding(
        texts: list[str], timings: dict[str, float] | None = None, padded_width: int | None = None,
    ) -> list[list[float]]:
        success = False
        try:
            try:
                vectors = (
                    engine.embed_timed(texts, timings, padded_width=padded_width)
                    if timings is not None and isinstance(engine, EmbeddingEngine) else engine.embed(texts)
                )
            except RuntimeError as exc:
                logging.error("Embedding inference failed: %s", type(exc).__name__)
                raise HTTPException(status_code=503, detail="Embedding inference unavailable") from exc
            if len(vectors) != len(texts) or any(
                len(vector) != DIMENSION or any(not math.isfinite(value) for value in vector) or not any(vector)
                for vector in vectors
            ):
                logging.error("Embedding inference returned invalid vectors")
                raise HTTPException(status_code=503, detail="Embedding inference unavailable")
            success = True
            return vectors
        finally:
            lifecycle.finish(success)

    @app.post("/v1/embeddings", dependencies=[Depends(authorize)])
    async def embeddings(request: Request) -> JSONResponse:
        nonlocal pending, credit, updated, active_batch
        is_query = request.headers.get(EMBEDDING_PRIORITY_HEADER) == "query"
        started = time.perf_counter()
        timings: dict[str, float] = {"queue": 0, "residual": 0}
        now = time.monotonic()
        credit = min(float(RATE_BURST), credit + (now - updated) * REQUESTS_PER_SECOND)
        updated = now
        if credit < 1:
            requests["rate_limited"] += 1
            raise HTTPException(status_code=429, detail="Embedding rate limit", headers={"Retry-After": "1"})
        credit -= 1
        body = bytearray()
        try:
            async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                async for part in request.stream():
                    if len(body) + len(part) > MAX_BODY_BYTES:
                        raise HTTPException(status_code=413, detail="Embedding request too large")
                    body.extend(part)
        except TimeoutError as exc:
            requests["timed_out"] += 1
            raise HTTPException(status_code=408, detail="Embedding request body timed out") from exc
        validated = time.perf_counter()
        timings["receive"] = validated - started
        try:
            payload = EmbeddingRequest.model_validate_json(body)
        except ValidationError:
            raise HTTPException(status_code=400, detail="Invalid embedding request") from None
        texts = [payload.input] if isinstance(payload.input, str) else payload.input
        if (
            payload.model != MODEL_ID or payload.dimensions not in (None, DIMENSION)
            or not texts or len(texts) > 8
            or any(not text.strip() or len(text) > 8192 for text in texts)
        ):
            raise HTTPException(status_code=400, detail="Invalid embedding request")
        timings["validate"] = time.perf_counter() - validated
        limit = 1 + max_queue if is_query else max(1, max_queue)
        if pending >= limit:
            requests["overloaded"] += 1
            raise HTTPException(status_code=429, detail="Embedding queue full", headers={"Retry-After": "1"})
        pending += 1
        task = None
        acquired = False
        vectors: list[list[float]] = []

        def on_finished(result: asyncio.Task[list[list[float]]]) -> None:
            nonlocal active_batch
            if not result.cancelled():
                result.exception()
            active_batch = None
            release_slot()

        def record_completion(result: asyncio.Task[list[list[float]]]) -> None:
            if not result.cancelled() and result.exception() is None:
                requests["completed"] += 1

        def retire_abandoned(_: asyncio.Task[list[list[float]]]) -> None:
            nonlocal pending
            pending -= 1

        try:
            async with asyncio.timeout(request_timeout):
                if not is_query and len(texts) > 1 and isinstance(engine, EmbeddingEngine) and device == "cpu":
                    batches, padded_width = await asyncio.to_thread(engine.background_batches, texts, timings)
                else:
                    batches, padded_width = [texts], None
                for index, batch in enumerate(batches):
                    queued = time.perf_counter()
                    previous = active_batch

                    def record_residual(_: asyncio.Task[list[list[float]]], since: float = queued) -> None:
                        timings["residual"] += time.perf_counter() - since

                    if previous is not None:
                        previous.add_done_callback(record_residual)
                    try:
                        await acquire_slot(is_query)
                    finally:
                        if previous is not None:
                            previous.remove_done_callback(record_residual)
                    timings["queue"] += time.perf_counter() - queued
                    acquired = True
                    if await request.is_disconnected():
                        raise HTTPException(status_code=408, detail="Embedding request disconnected")
                    try:
                        admitted = lifecycle.begin()
                    except (OSError, ValueError) as exc:
                        logging.error("Embedding maintenance status unavailable: %s", type(exc).__name__)
                        raise HTTPException(status_code=503, detail="Embedding maintenance status unavailable") from exc
                    if not admitted:
                        raise HTTPException(status_code=503, detail="Embedding service in maintenance")
                    task = asyncio.create_task(asyncio.to_thread(run_embedding, batch, timings, padded_width))
                    active_batch = task
                    acquired = False
                    task.add_done_callback(on_finished)
                    if index == len(batches) - 1:
                        task.add_done_callback(record_completion)
                    vectors.extend(await asyncio.shield(task))
        except TimeoutError as exc:
            requests["timed_out"] += 1
            raise HTTPException(status_code=504, detail="Embedding request timed out") from exc
        except HTTPException:
            requests["failed"] += 1
            raise
        finally:
            if task is not None and not task.done():
                task.add_done_callback(retire_abandoned)
            else:
                pending -= 1
            if acquired:
                release_slot()
        serialized = time.perf_counter()
        response = JSONResponse({
            "object": "list", "model": MODEL_ID,
            "data": [{"object": "embedding", "index": index, "embedding": vector} for index, vector in enumerate(vectors)],
        })
        timings["serialize"] = time.perf_counter() - serialized
        response.headers["Server-Timing"] = ", ".join(f"{key};dur={value * 1000:.3f}" for key, value in timings.items())
        return response

    if probe_key is not None:
        def authorize_probe(authorization: str | None) -> None:
            prefix = "Bearer "
            if (authorization is None or not authorization.startswith(prefix)
                    or not hmac.compare_digest(authorization[len(prefix):], probe_key)):
                raise HTTPException(status_code=401, detail="Unauthorized")

        @app.post("/internal/embedding-probe")
        def embedding_probe(authorization: str | None = Header(default=None)) -> dict[str, str | int]:
            authorize_probe(authorization)
            try:
                admitted = lifecycle.begin_probe()
            except (OSError, ValueError) as exc:
                logging.error("Embedding maintenance status unavailable: %s", type(exc).__name__)
                raise HTTPException(status_code=503, detail="Embedding maintenance status unavailable") from exc
            if not admitted:
                raise HTTPException(status_code=409, detail="Embedding probe requires idle maintenance")
            run_embedding(["synthetic readiness probe"])
            return {"status": "PASS", "model": MODEL_ID, "dimensions": DIMENSION}

        @app.post("/internal/embedding-warmup-complete")
        def complete_warmup(authorization: str | None = Header(default=None)) -> dict[str, str]:
            authorize_probe(authorization)
            try:
                completed = lifecycle.complete_warmup()
            except (OSError, ValueError) as exc:
                logging.error("Embedding maintenance status unavailable: %s", type(exc).__name__)
                raise HTTPException(status_code=503, detail="Embedding maintenance status unavailable") from exc
            if not completed:
                raise HTTPException(status_code=409, detail="Embedding warmup not verified")
            return {"status": "PASS"}

    return app


def watch_supervisor(lifecycle: EmbeddingLifecycle, timeout: float, server_ready: threading.Event,
                     servers: list[ShutdownServer], progress: StartupProgress | None = None) -> None:
    def record(event: str) -> None:
        if progress is not None:
            try:
                progress.emit(event)
            except OSError as exc:
                logging.error("Embedding shutdown event could not be recorded: %s", type(exc).__name__)

    while True:
        try:
            command = sys.stdin.buffer.read(1)
        except OSError as exc:
            logging.error("Embedding supervisor pipe failed: %s", type(exc).__name__)
            break
        if command in (b"", b"S"):
            break
    lifecycle.supervisor_lost()
    record("CHILD_STOP_REQUESTED")
    logging.info("Embedding supervisor requested shutdown or disconnected; draining requests")
    if not lifecycle.wait_drained(timeout):
        record("DRAIN_TIMEOUT")
        logging.error("Embedding supervisor-loss drain timed out; service remains in maintenance")
        return
    if not server_ready.wait(timeout):
        record("SERVER_WAIT_TIMEOUT")
        logging.error("Embedding server did not become ready for shutdown; initialization remains unconfirmed")
        return
    servers[0].should_exit = True
    record("SERVER_STOP_REQUESTED")


def watch_stop_file(lifecycle: EmbeddingLifecycle, stop_file: Path, server: ShutdownServer, timeout: float) -> None:
    while not stop_file.exists():
        time.sleep(0.2)
    lifecycle.supervisor_lost()
    if not lifecycle.wait_drained(timeout):
        logging.error("Embedding shutdown did not drain within the timeout; remaining in maintenance")
        return
    server.should_exit = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-directory", type=Path, required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument("--port", type=int, default=25110)
    parser.add_argument("--supervised", action="store_true")
    parser.add_argument("--drain-timeout", type=float, default=30)
    parser.add_argument("--start-in-maintenance", action="store_true")
    parser.add_argument("--probe-key-file", type=Path)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--cpu-threads", type=int, default=4)
    parser.add_argument("--managed-stop", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise ValueError("Port must be between 1024 and 65535")
    if not 0 < args.drain_timeout <= 600:
        raise ValueError("Drain timeout must be between 0 and 600 seconds")
    if not 1 <= args.cpu_threads <= 16 or (args.supervised and args.device != "cuda"):
        parser.error("CPU threads must be 1–16; the GPU supervisor requires CUDA")
    if args.managed_stop and args.supervised:
        parser.error("Managed stop and supervisor stdin control are mutually exclusive")
    if args.start_in_maintenance != (args.probe_key_file is not None) or (
        args.start_in_maintenance and not args.supervised
    ):
        raise ValueError("Maintenance startup requires supervision and a probe key")
    _require_private_directory(args.api_key_file.parent)
    _require_private_file(args.api_key_file)
    key = args.api_key_file.read_text(encoding="utf-8").strip()
    if len(key) < 32:
        raise ValueError("An embedding API key of at least 32 characters is required")
    probe_key = None
    if args.probe_key_file is not None:
        if args.probe_key_file.parent != args.api_key_file.parent:
            raise ValueError("Embedding probe key must be in the identity directory")
        _require_private_file(args.probe_key_file)
        probe_key = args.probe_key_file.read_text(encoding="utf-8").strip()
        if len(probe_key) < 32 or hmac.compare_digest(probe_key, key):
            raise ValueError("A distinct embedding probe key of at least 32 characters is required")
    lock_path = args.api_key_file.parent / "embedding-service.lock"
    if lock_path.is_symlink():
        raise ValueError("Embedding lock must not be a symlink")
    if lock_path.exists():
        _require_private_file(lock_path)
    lock = PrivateSingleInstanceLock(lock_path)
    if not lock.acquire():
        raise RuntimeError("EMBEDDING_SERVICE_ALREADY_RUNNING")
    progress: StartupProgress | None = None
    try:
        stop_file = args.api_key_file.parent / "r13-07-embedding.stop"
        if args.managed_stop and stop_file.exists():
            raise RuntimeError("EMBEDDING_STOP_MARKER_PRESENT")
        lifecycle = EmbeddingLifecycle(args.api_key_file.parent / MAINTENANCE_FILE,
                                       warmup_required=args.start_in_maintenance)
        if args.start_in_maintenance and not lifecycle.maintenance_marker_present():
            raise RuntimeError("EMBEDDING_MAINTENANCE_REQUIRED_DURING_STARTUP")
        server_ready = threading.Event()
        servers: list[ShutdownServer] = []
        instance_id = os.environ.get("R12C_EMBEDDING_INSTANCE_ID")
        if args.supervised and (instance_id is None or len(instance_id) != 32
                                or any(ch not in "0123456789abcdef" for ch in instance_id)):
            raise ValueError("EMBEDDING_INSTANCE_ID_INVALID")
        if args.supervised:
            _register_managed_service(args.api_key_file.parent, instance_id)
        progress = StartupProgress(args.api_key_file.parent if args.supervised else None, instance_id,
                                   lifecycle.stop_requested)
        if args.supervised:
            threading.Thread(target=watch_supervisor,
                             args=(lifecycle, args.drain_timeout, server_ready, servers, progress),
                             daemon=True).start()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", args.port))
        engine = EmbeddingEngine(args.model_directory, progress, device=args.device, cpu_threads=args.cpu_threads)
        engine.load()
        lifecycle.model_ready(warmed=not args.start_in_maintenance)
        if lifecycle.stop_requested.is_set() or (
            lifecycle.maintenance_marker_present() != args.start_in_maintenance
        ):
            raise RuntimeError("EMBEDDING_MAINTENANCE_ACTIVE_DURING_STARTUP")
        import uvicorn

        progress.emit("HTTP_BIND_START")
        server = _startup_logging_server(uvicorn.Config(create_app(
            engine, key, lifecycle, instance_id, probe_key, device=args.device,
        ),
                                                        host="127.0.0.1", port=args.port, access_log=False),
                                         progress, lifecycle)
        servers.append(server)
        server_ready.set()
        if args.managed_stop:
            threading.Thread(target=watch_stop_file, args=(lifecycle, stop_file, server, args.drain_timeout),
                             daemon=True).start()
        server.run()
    finally:
        try:
            if progress is not None:
                progress.emit("SERVICE_EXITING")
        finally:
            lock.release()


if __name__ == "__main__":
    main()
