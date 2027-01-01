"""Adapters for the local Worker runtimes, independent of the installed admin pipe."""

import json
import math
import secrets
import time
import uuid
from pathlib import Path

import httpx

from apps.local_model_worker.config import _require_private_directory
from apps.local_model_worker.gpu_manager import Manager, ManagerConfig
from apps.local_model_worker.gpu_pool import ModelSpec
from apps.local_model_worker.gpu_supervisor_control import current_token_identity
from apps.local_model_worker.private_file import open_private
from apps.local_model_worker.r12c_claim_admission import ClaimAdmissionFile
from apps.local_model_worker.r12c_embedding_service import DIMENSION, MODEL_ID
from apps.local_model_worker.r12c_embedding_supervisor import (
    EmbeddingSupervisorConfig,
    _windows_loopback_listeners,
)
from apps.local_model_worker.r12c_model_service import ChatResult, ModelServiceConfig, ModelServiceManager


def private_directory(path: Path) -> Path:
    import ntsecuritycon
    import win32security as security

    if not path.exists():
        path.mkdir()
        sid = security.ConvertStringSidToSid(current_token_identity()[0])
        acl = security.ACL()
        acl.AddAccessAllowedAceEx(security.ACL_REVISION,
                                  security.CONTAINER_INHERIT_ACE | security.OBJECT_INHERIT_ACE,
                                  ntsecuritycon.FILE_ALL_ACCESS, sid)
        security.SetNamedSecurityInfo(
            str(path), security.SE_FILE_OBJECT,
            security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION
            | security.PROTECTED_DACL_SECURITY_INFORMATION, sid, None, acl, None)
    _require_private_directory(path)
    return path


def _key(directory: Path, name: str) -> Path:
    path = directory / name
    with open_private(path, "x", encoding="utf-8") as stream:
        stream.write(secrets.token_urlsafe(48))
    return path


def _check_listener(port: int, pid: int | None) -> None:
    if not pid or _windows_loopback_listeners(port) != {("127.0.0.1", pid)}:
        raise RuntimeError("LOCAL_MODEL_LISTENER_MISMATCH")


class QwenProvider:
    def __init__(self, spec: ModelSpec, directory: Path):
        self.service = ModelServiceManager(ModelServiceConfig(
            **spec.launch, model=spec.weights, port=spec.port, identity_directory=directory,
            api_key_file=_key(directory, "model.key"), max_restarts=0, router_child=True))

    @property
    def pid(self) -> int | None:
        return self.service.pid

    def start(self) -> None:
        self.service.start()
        try:
            self.service.verify_loaded()
            _check_listener(self.service.config.port, self.pid)
        except BaseException:
            self.service.stop()
            raise

    def infer(self, text: str) -> str:
        return self.chat([{"role": "user", "content": text}])

    def chat(self, messages: list[dict[str, str]], max_tokens: int | None = None) -> str:
        return self.chat_detailed(messages, max_tokens).content

    def chat_detailed(
        self, messages: list[dict[str, str]], max_tokens: int | None = None, *, json_schema: dict | None = None,
    ) -> ChatResult:
        _check_listener(self.service.config.port, self.pid)
        if json_schema is not None:
            return self.service.chat_detailed(messages, max_tokens, json_schema=json_schema)
        return self.service.chat_detailed(messages, max_tokens)

    def cancel_active(self) -> None:
        self.service.cancel_active()

    def drain(self) -> None:
        _check_listener(self.service.config.port, self.pid)
        self.service.wait_idle()

    def release(self) -> None:
        self.service.stop()


class GteProvider:
    def __init__(self, spec: ModelSpec, directory: Path, configs: Path):
        template = configs / str(spec.launch["template"])
        raw = json.loads(template.read_text(encoding="utf-8-sig"))
        identity = private_directory(directory / "service")
        raw.update(port=spec.port, identity_directory=identity, model_directory=spec.weights,
                   worker_id="r13-" + uuid.uuid4().hex,
                   claim_admission_file=identity / "worker-claim-admission.json",
                   api_key_file=_key(identity, "embedding-api.key"),
                   probe_key_file=_key(identity, "embedding-probe.key"))
        config = EmbeddingSupervisorConfig.model_validate(raw)
        if spec.model_id != MODEL_ID or not config.allow_real_managed or not config.start_in_maintenance:
            raise ValueError("GTE_TEST_CONFIG_INVALID")
        path = directory / "gte.json"
        with open_private(path, "x", encoding="utf-8") as stream:
            stream.write(config.model_dump_json())
        ClaimAdmissionFile(config.claim_admission_file, config.worker_id).set_admission(
            "CLOSED", initialize=True)
        self.manager = Manager(ManagerConfig(
            identity_directory=private_directory(directory / "manager"), gte_config=path,
            authorized_sid=current_token_identity()[0], isolated_real_managed=True,
            gte_minimum_free_mib=spec.budget_mib))
        self._pid = None
        self.instance = None

    @property
    def pid(self) -> int | None:
        return self._pid

    def _operation(self, name: str) -> dict:
        op_id = uuid.uuid4().hex
        result = self.manager.request({"operation": name, "operation_id": op_id})
        if not result.get("ok"):
            raise RuntimeError(result.get("error", "GTE_REQUEST_FAILED"))
        deadline = time.monotonic() + self.manager.gte.startup_timeout_seconds + 120
        while time.monotonic() < deadline:
            record = self.manager.request({"operation": "operation", "operation_id": op_id})["operation"]
            if record["status"] == "SUCCEEDED":
                return record.get("result") or {}
            if record["status"] not in {"RUNNING", "PREPARING"}:
                raise RuntimeError((record.get("result") or {}).get("error", "GTE_OPERATION_FAILED"))
            time.sleep(0.25)
        raise TimeoutError("GTE_OPERATION_PENDING")

    def start(self) -> None:
        if not self.manager.lock.acquire():
            raise RuntimeError("GTE_MANAGER_BUSY")
        try:
            self.manager.activate()
            self._operation("resume")
            status = self.manager.status()
            if status["state"] != "RUNNING" or status["supervisor_phase"] != "READY":
                raise RuntimeError("GTE_NOT_READY")
            self._pid = status["process_identity"][0]
            self.instance = status["instance_id"]
        except BaseException:
            self.manager.lock.release()
            raise

    def infer(self, text: str) -> list[float]:
        conf = self.manager.gte
        _check_listener(conf.port, self.pid)
        with httpx.Client(base_url=f"http://127.0.0.1:{conf.port}", trust_env=False, timeout=30,
                          headers={"Authorization": "Bearer " + conf.api_key_file.read_text().strip()}) as client:
            status = client.get("/v1/status").raise_for_status().json()
            if status["instance_id"] != self.instance or status["maintenance"]:
                raise RuntimeError("GTE_INSTANCE_UNAVAILABLE")
            response = client.post("/v1/embeddings", json={"model": MODEL_ID, "input": text})
            vector = response.raise_for_status().json()["data"][0]["embedding"]
            if len(vector) != DIMENSION or not all(math.isfinite(x) for x in vector):
                raise RuntimeError("GTE_INVALID_VECTOR")
            return vector

    def drain(self) -> None:
        self._operation("pause")
        self._operation("drain")
        if self.manager.status()["admission_state"] != "DRAINED":
            raise RuntimeError("GTE_DRAIN_UNCONFIRMED")

    def release(self) -> None:
        result = self._operation("release")
        if result["process_exit"] != "CONFIRMED" or result["gpu_release"] != "CONSISTENT":
            raise RuntimeError("GTE_RELEASE_UNCONFIRMED")
        self._pid = None
        self.manager.lock.release()


def lumine_startup(spec: ModelSpec) -> tuple[list[str], dict[str, str]]:
    """Plan only: no game client, screen capture or input injection."""
    python = Path(str(spec.launch["python"]))
    index = json.loads((spec.weights / "model.safetensors.index.json").read_text())
    shards = set(index["weight_map"].values())
    if (not python.is_file() or not shards or not spec.port or spec.provider != "sash"
            or not all((spec.weights / file).is_file() for file in shards)):
        raise RuntimeError("LUMINE_RUNTIME_OR_CHECKPOINT_MISSING")
    return ([str(python), "-X", "utf8", "-m", "sash.server", "--host", "127.0.0.1",
             "--port", str(spec.port)], {"MODEL_PATH": str(spec.weights), "HF_HUB_OFFLINE": "1"})
