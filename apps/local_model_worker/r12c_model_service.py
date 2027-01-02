"""Own and supervise a loopback-only llama.cpp model process."""

import hashlib
import os
import re
import signal
import socket
import subprocess
from threading import Lock, RLock
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from pydantic import BaseModel, Field, field_validator

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from scripts.windows_worker_heartbeat import SingleInstanceLock


class ModelServiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class ChatResult:
    content: str
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class ModelServiceConfig(BaseModel):
    executable: Path
    model: Path
    model_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    api_key_file: Path
    identity_directory: Path
    alias: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    port: int = Field(ge=1024, le=65535)
    startup_timeout_seconds: float = Field(default=180, gt=0, le=600)
    max_restarts: int = Field(default=2, ge=0, le=10)
    router_child: bool = False
    max_tokens: int = Field(default=2048, ge=1, le=32768)
    ctx_size: int = Field(default=4096, ge=1024, le=131072)
    context_checkpoints: int | None = Field(default=None, ge=0)
    generation_timeout_seconds: float = Field(default=300, gt=0, le=3600)

    @field_validator("executable", "model", "api_key_file", "identity_directory")
    @classmethod
    def absolute_path(cls, value: Path) -> Path:
        if not value.is_absolute():
            raise ValueError("model service paths must be absolute")
        return value


class ModelServiceManager:
    def __init__(self, config: ModelServiceConfig) -> None:
        self.config = config
        self._lock = SingleInstanceLock(config.identity_directory / "model-service.lock")
        self._lock_held = False
        self._process: subprocess.Popen | None = None
        self._log = None
        self._verified_pid: int | None = None
        self._restart_count = 0
        self._active_client: httpx.Client | None = None
        self._generation_lock = Lock()
        self._lifecycle_lock = RLock()

    def _verify_inputs(self) -> None:
        _require_private_directory(self.config.identity_directory)
        _require_private_file(self.config.api_key_file)
        if self.config.api_key_file.parent != self.config.identity_directory:
            raise ModelServiceError("MODEL_KEY_MUST_BE_IN_IDENTITY_DIRECTORY")
        if not self.config.executable.is_file() or not self.config.model.is_file():
            raise ModelServiceError("MODEL_SERVICE_INPUT_MISSING")
        digest = hashlib.sha256()
        with self.config.model.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != self.config.model_sha256:
            raise ModelServiceError("MODEL_HASH_MISMATCH")

    def start(self) -> None:
        with self._lifecycle_lock:
            self._start_owned()

    def _start_owned(self) -> None:
        if self._process is not None:
            raise ModelServiceError("MODEL_ALREADY_OWNED")
        self._verify_inputs()
        lock_path = self.config.identity_directory / "model-service.lock"
        if lock_path.is_symlink():
            raise ModelServiceError("MODEL_LOCK_MUST_NOT_BE_A_SYMLINK")
        if lock_path.exists():
            _require_private_file(lock_path)
        if not self._lock.acquire():
            raise ModelServiceError("MODEL_MANAGER_ALREADY_RUNNING")
        self._lock_held = True
        try:
            self._spawn()
        except (OSError, ValueError, ModelServiceError):
            self._release_lock()
            raise

    def _port_holder_hint(self) -> str:
        try:
            output = subprocess.run(
                ["netstat", "-ano"],
                capture_output=True, text=True, timeout=10, check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError, ValueError):
            return ""
        pids: list[str] = []
        for line in output.splitlines():
            if f":{self.config.port}" in line:
                parts = line.split()
                if parts and parts[-1].isdigit():
                    pids.append(parts[-1])
        if not pids:
            return ""
        return f" (held by PID {', '.join(dict.fromkeys(pids))})"

    def _spawn(self) -> None:
        name = f"model-service-{time.time_ns()}.log"
        log_path = self.config.identity_directory / name
        self._log = log_path.open("x", encoding="utf-8")
        try:
            _require_private_file(log_path)
            with socket.socket() as sock:
                try:
                    sock.bind(("127.0.0.1", self.config.port))
                except OSError as exc:
                    hint = self._port_holder_hint()
                    self._log.write(
                        f"MODEL_PORT_UNAVAILABLE: 127.0.0.1:{self.config.port} already in use{hint}\n"
                    )
                    self._log.write(f"bind error: {exc!r}\n")
                    self._log.write(
                        "hint: another process is listening on the configured model port; "
                        "choose a free port in configs/gpu-pool-5090.json or stop the conflicting process\n"
                    )
                    self._log.flush()
                    self._log.close()
                    self._log = None
                    raise ModelServiceError(
                        f"MODEL_PORT_UNAVAILABLE: port {self.config.port} already in use{hint}"
                    ) from exc
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            # Blackwell (RTX 5090, sm_120/121) intermittently deadlocks during
            # decode when CUDA graphs are enabled: generation stalls after a few
            # tokens and never completes (observed as a hard hang, not slow output).
            env = {
                **os.environ,
                "LLAMA_GRAPH_REUSE_DISABLE": "1",
                "GGML_CUDA_DISABLE_GRAPHS": "1",
            }
            if self.config.router_child:
                env["LLAMA_SERVER_ROUTER_PORT"] = "0"
                env["LLAMA_SERVER_CHILD_MODE"] = "normal"
            self._process = subprocess.Popen(
                [
                    str(self.config.executable), "--model", str(self.config.model),
                    "--host", "127.0.0.1", "--port", str(self.config.port),
                    "--n-gpu-layers", "99", "--ctx-size", str(self.config.ctx_size),
                    "--alias", self.config.alias,
                    "--api-key-file", str(self.config.api_key_file), "--no-webui", "--parallel", "1",
                    "--slot-prompt-similarity", "0",
                    "--cache-ram", "0",
                    *(["--ctx-checkpoints", str(self.config.context_checkpoints)]
                      if self.config.context_checkpoints is not None else []),
                    "--verbose",
                ],
                stdin=subprocess.PIPE if self.config.router_child else None,
                env=env,
                cwd=self.config.executable.parent, stdout=self._log, stderr=subprocess.STDOUT,
                creationflags=flags,
            )
        except (OSError, ValueError):
            if self._log is not None:
                self._log.close()
                self._log = None
            raise
        self._verified_pid = None

    def _gpu_process_present(self) -> bool:
        if self._process is None:
            return False
        result = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return any(line.strip() == str(self._process.pid) for line in result.stdout.splitlines())

    def _client(self) -> httpx.Client:
        _require_private_file(self.config.api_key_file)
        key = self.config.api_key_file.read_text(encoding="utf-8").strip()
        if not key:
            raise ModelServiceError("MODEL_API_KEY_EMPTY")
        return httpx.Client(
            base_url=f"http://127.0.0.1:{self.config.port}",
            headers={"Authorization": f"Bearer {key}"}, timeout=5, trust_env=False,
        )

    @property
    def pid(self) -> int | None:
        process = self._process
        return process.pid if process is not None and process.poll() is None else None

    def complete(self, text: str) -> str:
        return self.chat([{"role": "user", "content": text}])

    def chat(self, messages: list[dict[str, str]], max_tokens: int | None = None) -> str:
        return self.chat_detailed(messages, max_tokens).content

    def chat_detailed(
        self, messages: list[dict[str, str]], max_tokens: int | None = None, *, json_schema: dict | None = None,
        timeout_seconds: float | None = None,
    ) -> ChatResult:
        with self._generation_lock:
            with self._lifecycle_lock:
                process = self._process
                if process is None or process.poll() is not None or process.pid != self._verified_pid:
                    raise ModelServiceError("MODEL_NOT_READY")
                client = self._client()
                self._active_client = client
            return self._chat_owned(process, client, messages, max_tokens, json_schema, timeout_seconds)

    def _chat_owned(
        self, process: subprocess.Popen, client: httpx.Client, messages: list[dict[str, str]],
        max_tokens: int | None, json_schema: dict | None = None, timeout_seconds: float | None = None,
    ) -> ChatResult:
        token_budget = self.config.max_tokens if max_tokens is None else max_tokens
        try:
            if not isinstance(token_budget, int) or not 1 <= token_budget <= 32768:
                raise ModelServiceError("MODEL_MAX_TOKENS_INVALID")
            configured_timeout = self.config.generation_timeout_seconds
            timeout = configured_timeout if timeout_seconds is None else min(configured_timeout, timeout_seconds)
            if timeout <= 0:
                raise ModelServiceError("MODEL_GENERATION_TIMEOUT")
            response = client.post("/v1/chat/completions", json={
                "model": self.config.alias, "messages": messages,
                "chat_template_kwargs": {"enable_thinking": False}, "temperature": 0,
                "max_tokens": token_budget,
                **({"response_format": {"type": "json_object", "schema": json_schema}} if json_schema else {}),
            }, timeout=timeout)
            body = response.raise_for_status().json()
            choice = body["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ModelServiceError("MODEL_EMPTY_RESPONSE")
            usage = body.get("usage") or {}
            return ChatResult(
                content=content,
                finish_reason=choice.get("finish_reason"),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                total_tokens=usage.get("total_tokens"),
            )
        except httpx.TimeoutException as exc:
            cancelled = self._active_client is client and client.is_closed
            # A stalled owned process must be recycled even if Core has dropped the request.
            self._stop_timed_out_process(process)
            if cancelled:
                raise ModelServiceError("MODEL_GENERATION_CANCELLED") from exc
            raise ModelServiceError("MODEL_GENERATION_TIMEOUT") from exc
        except httpx.HTTPError:
            if self._active_client is client and client.is_closed:
                raise ModelServiceError("MODEL_GENERATION_CANCELLED")
            raise
        finally:
            if self._active_client is client:
                self._active_client = None
            client.close()

    def cancel_active(self) -> None:
        client = self._active_client
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    def wait_idle(self, timeout: float = 30) -> None:
        deadline = time.monotonic() + timeout
        with self._client() as client:
            while time.monotonic() < deadline:
                slots = client.get("/slots").raise_for_status().json()
                if isinstance(slots, list) and slots and all(
                    slot.get("is_processing") is False for slot in slots
                ):
                    return
                time.sleep(0.2)
        raise ModelServiceError("MODEL_DRAIN_UNCONFIRMED")

    def is_ready(self) -> bool:
        process = self._process
        if process is None or process.poll() is not None or self._verified_pid != process.pid:
            return False
        try:
            with self._client() as client:
                health = client.get("/health")
                models = client.get("/v1/models")
                if health.status_code != 200 or models.status_code != 200:
                    return False
                data = models.json().get("data")
                if not isinstance(data, list) or not any(
                    isinstance(item, dict) and item.get("id") == self.config.alias for item in data
                ):
                    return False
            return self._gpu_process_present()
        except (httpx.RequestError, OSError, subprocess.SubprocessError, ValueError):
            return False

    def verify_loaded(self) -> None:
        process = self._process
        if process is None:
            raise ModelServiceError("MODEL_NOT_STARTED")
        deadline = time.monotonic() + self.config.startup_timeout_seconds
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise ModelServiceError("MODEL_PROCESS_EXITED")
            try:
                with self._client() as client:
                    health = client.get("/health")
                    models = client.get("/v1/models")
                    data = models.json().get("data") if models.status_code == 200 else None
                    if health.status_code != 200 or not isinstance(data, list) or not any(
                        isinstance(item, dict) and item.get("id") == self.config.alias for item in data
                    ):
                        time.sleep(0.5)
                        continue
                    if not self._gpu_process_present():
                        time.sleep(0.5)
                        continue
                    if self._log is None:
                        raise ModelServiceError("MODEL_LOG_MISSING")
                    self._log.flush()
                    log_text = Path(self._log.name).read_text(encoding="utf-8", errors="replace")
                    if not re.search(r"offloaded [1-9]\d*/\d+ layers to GPU", log_text, re.IGNORECASE):
                        time.sleep(0.5)
                        continue
                    response = client.post(
                        "/v1/chat/completions",
                        json={
                            "model": self.config.alias,
                            "messages": [{"role": "user", "content": "Reply with OK."}],
                            "chat_template_kwargs": {"enable_thinking": False},
                            "max_tokens": 16,
                        },
                        timeout=60,
                    )
                    response.raise_for_status()
                    content = response.json()["choices"][0]["message"]["content"]
                    if not isinstance(content, str) or not content.strip() or not self._gpu_process_present():
                        raise ModelServiceError("MODEL_GPU_PROBE_FAILED")
                    self._verified_pid = process.pid
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.5)
        raise ModelServiceError("MODEL_STARTUP_TIMEOUT")

    def recover_if_exited(self) -> bool:
        with self._lifecycle_lock:
            if self._process is None:
                raise ModelServiceError("MODEL_NOT_STARTED")
            if self._process.poll() is None:
                return False
            self._restart()
            return True

    def recover_if_unhealthy(self) -> bool:
        with self._generation_lock, self._lifecycle_lock:
            if self._process is None:
                raise ModelServiceError("MODEL_NOT_STARTED")
            if self.is_ready():
                return False
            if self._process.poll() is None:
                self._stop_process(self._process, 30)
            self._restart()
            return True

    def _restart(self) -> None:
        self._verified_pid = None
        if self._log is not None:
            self._log.close()
            self._log = None
        self._process = None
        if self._restart_count >= self.config.max_restarts:
            raise ModelServiceError("MODEL_RESTART_LIMIT_REACHED")
        self._restart_count += 1
        self._spawn()
        self.verify_loaded()

    def stop(self, timeout: float = 30) -> None:
        with self._lifecycle_lock:
            self._stop_owned(timeout)

    def _stop_owned(self, timeout: float) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            try:
                self._stop_process(process, timeout)
            except ModelServiceError:
                if process.poll() is not None:
                    raise
                # A CUDA-wedged llama-server ignores graceful exit; leaving it alive orphans its port and VRAM.
                self._kill_owned(process, timeout)
        self._verified_pid = None
        self._process = None
        if self._log is not None:
            self._log.close()
            self._log = None
        self._release_lock()

    def _kill_owned(self, process: subprocess.Popen, timeout: float) -> None:
        try:
            process.kill()
            process.wait(timeout=max(timeout, 5.0))
        except (OSError, subprocess.SubprocessError) as exc:
            if process.poll() is None:
                self._verified_pid = None
                raise ModelServiceError("MODEL_FORCED_STOP_UNCONFIRMED") from exc

    def _stop_timed_out_process(self, process: subprocess.Popen) -> None:
        with self._lifecycle_lock:
            if self._process is process:
                self.force_stop()

    def force_stop(self, timeout: float = 5) -> None:
        """Terminate an owned wedged model process when graceful drain/exit cannot respond."""
        with self._lifecycle_lock:
            self._force_stop_owned(timeout)

    def _force_stop_owned(self, timeout: float) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            try:
                self._stop_process(process, min(timeout, 3.0))
            except ModelServiceError:
                self._kill_owned(process, timeout)
        self._verified_pid = None
        self._process = None
        if self._log is not None:
            self._log.close()
            self._log = None
        self._release_lock()

    def _stop_process(self, process: subprocess.Popen, timeout: float) -> None:
        if self.config.router_child:
            # llama.cpp b11146 acknowledges its router's exit command over private stdin.
            if process.stdin is None:
                raise ModelServiceError("MODEL_CONTROL_PIPE_MISSING")
            if not process.stdin.closed:
                process.stdin.write(b"cmd_router_to_child:exit\n")
                process.stdin.close()
        else:
            process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ModelServiceError("MODEL_GRACEFUL_STOP_TIMEOUT") from exc
        if self.config.router_child and code != 0:
            raise ModelServiceError("MODEL_CHILD_EXIT_FAILED")

    def _release_lock(self) -> None:
        if self._lock_held:
            self._lock.release()
            self._lock_held = False
