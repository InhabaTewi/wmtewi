"""One GPU, fixed local providers. Routing and external authorization belong to Core."""

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(min_length=1)
    display_name: str | None = Field(default=None, max_length=256)
    voice_name: str | None = Field(default=None, max_length=256)
    model_type: Literal["embedding", "llm", "tts", "vision"]
    model_instance_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    provider: str
    weights: Path
    launch: dict[str, str | int]
    port: int | None = Field(default=None, ge=1024, le=65535)
    budget_mib: int = Field(gt=0, strict=True)
    priority: int = Field(default=0, ge=0, le=100)
    retention: Literal["evictable", "pinned"] = "evictable"
    idle_unload_seconds: int | None = Field(default=None, ge=0)
    disabled_reason: str | None = None

    @model_validator(mode="after")
    def check_target(self):
        if self.port in {25109, 25110, 18081} or not self.weights.is_absolute():
            raise ValueError("RESERVED_PORT_OR_RELATIVE_WEIGHTS")
        return self


class Provider(Protocol):
    @property
    def pid(self) -> int | None: ...
    def start(self) -> None: ...
    def infer(self, text: str) -> object: ...
    def drain(self) -> None: ...
    def release(self) -> None: ...


@dataclass
class _Slot:
    spec: ModelSpec
    runtime: Provider | None
    state: str = "REGISTERED"
    generation: str | None = None
    active: set[str] = field(default_factory=set)
    last_used: float | None = None
    error: str | None = None
    release_evidence: dict | None = None


def core_status(snapshot: dict) -> dict:
    """Export local capacity, not launch details, inference payloads or routing decisions."""
    fields = ("model_id", "display_name", "voice_name", "model_type", "model_instance_id",
              "provider", "state", "available", "loaded", "budget_mib", "active_requests",
              "last_used", "generation", "leases", "disabled_reason", "error")
    return {
        "schema": "wmtewi.local-gpu.v1",
        "models": [{key: model[key] for key in fields} for model in snapshot["models"]],
        "gpu": {key: snapshot["gpu"].get(key) for key in
                ("total_mib", "free_mib", "used_mib", "sampled_at")},
        "reserve_mib": snapshot["reserve_mib"],
        "queue": snapshot["queue"], "recent_tasks": snapshot["recent_tasks"],
    }


class MultiModelManager:
    def __init__(self, inventory: Callable[[], dict], reserve_mib: int = 2048,
                 publish: Callable[[dict], None] | None = None):
        if reserve_mib < 0:
            raise ValueError("INVALID_GPU_RESERVE")
        self.inventory = inventory
        self.reserve = reserve_mib
        self.publish = publish
        self.slots: dict[str, _Slot] = {}
        self.condition = threading.Condition()
        self.waiting: list[dict] = []
        self.history: deque[dict] = deque(maxlen=32)
        self.changing = False
        self.gpu: dict = {}
        self.gte_inventory_complete = False

    def register(self, spec: ModelSpec, provider: Provider | None) -> None:
        with self.condition:
            if spec.model_instance_id in self.slots or any(
                (spec.port is not None and spec.port == slot.spec.port)
                or (provider is not None and provider is slot.runtime) for slot in self.slots.values()
            ):
                raise ValueError("DUPLICATE_INSTANCE_PORT_OR_PROVIDER")
            if provider is None and not spec.disabled_reason:
                raise ValueError("MISSING_PROVIDER")
            self.slots[spec.model_instance_id] = _Slot(spec, provider)
            self._notify()

    def _notify(self) -> None:
        self.condition.notify_all()
        if self.publish:
            try:
                self.publish(self.status())
            except OSError:
                logging.getLogger(__name__).exception("GPU pool status publication failed")

    def _blocked(self, slot: _Slot) -> str | None:
        if slot.spec.disabled_reason:
            return slot.spec.disabled_reason
        if (slot.spec.provider == "gte-manager" and not self.gte_inventory_complete
                and slot.state in {"REGISTERED", "SUSPENDED"}):
            return "GTE_GPU_RELEASE_BASELINE_UNCONFIRMED"
        return None

    def status(self, instance: str | None = None) -> dict:
        with self.condition:
            models = []
            for slot in ([self.slots[instance]] if instance else self.slots.values()):
                reason = self._blocked(slot)
                models.append({**slot.spec.model_dump(mode="json"), "state": slot.state,
                               "disabled_reason": reason,
                               "available": not reason and slot.state not in {"FAILED", "DRAINING", "RELEASING"},
                               "loaded": slot.state in {"READY", "DRAINING", "RELEASING"},
                               "generation": slot.generation, "last_used": slot.last_used,
                               "active_requests": len(slot.active), "leases": sorted(slot.active),
                               "pid": slot.runtime.pid if slot.runtime else None,
                               "error": slot.error, "last_release": slot.release_evidence})
            return {"models": models, "gpu": dict(self.gpu), "reserve_mib": self.reserve,
                    "queue": [dict(t) for t in self.waiting], "recent_tasks": list(self.history)}

    def _sample(self) -> dict:
        sample = self.inventory()
        devices = sample.get("devices")
        if not isinstance(devices, list) or len(devices) != 1:
            raise RuntimeError("ONE_GPU_REQUIRED")
        device = devices[0]
        if (any(type(device.get(k)) is not int or device[k] < 0
                for k in ("free_mib", "used_mib", "total_mib"))
                or not device.get("uuid") or not isinstance(sample.get("processes"), list)):
            raise RuntimeError("GPU_MEMORY_UNKNOWN")
        with self.condition:
            self.gte_inventory_complete = all(
                p.get("process_identity", {}).get("status") == "OBSERVED" for p in sample["processes"]
            )
            self.gpu = {**device, "sampled_at": time.time()}
        return sample

    def refresh(self) -> dict:
        self._sample()
        with self.condition:
            self._notify()
            return self.status()

    def _victim(self) -> _Slot | None:
        idle = (s for s in self.slots.values() if s.state == "READY" and not s.active
                and s.spec.retention == "evictable")
        return min(idle, key=lambda s: (s.spec.priority, s.last_used or 0), default=None)

    def _release(self, slot: _Slot) -> None:
        provider = slot.runtime
        assert provider is not None
        with self.condition:
            if slot.state != "READY" or slot.active:
                raise RuntimeError("MODEL_NOT_IDLE")
            slot.state = "DRAINING"
            self._notify()
        try:
            provider.drain()
            before = self._sample()
            pid = provider.pid
            with self.condition:
                slot.state = "RELEASING"
                self._notify()
            provider.release()
            after = self._sample()
            old, new = before["devices"][0], after["devices"][0]
            delta = old["used_mib"] - new["used_mib"]
            absent = not any(p["pid"] == pid for p in after["processes"])
            observed = any(p["pid"] == pid for p in before["processes"])
            consistent = (pid is not None and provider.pid is None and observed and absent
                          and old["uuid"] == new["uuid"] and delta > 0)
            with self.condition:
                slot.release_evidence = {"pid": pid, "generation": slot.generation,
                                         "before_mib": old["used_mib"], "after_mib": new["used_mib"],
                                         "delta_mib": delta, "gpu_pid_absent": absent,
                                         "gpu_release": "CONSISTENT" if consistent else "UNCONFIRMED"}
                if not consistent:
                    raise RuntimeError("GPU_RELEASE_UNCONFIRMED")
                slot.state = "SUSPENDED"
        except Exception as exc:
            with self.condition:
                slot.state, slot.error = "FAILED", type(exc).__name__
            raise

    def release(self, instance: str) -> None:
        with self.condition:
            slot = self.slots[instance]
            if self.changing or slot.active:
                raise RuntimeError("MODEL_BUSY")
            if slot.state in {"REGISTERED", "SUSPENDED"}:
                return
            self.changing = True
        try:
            self._release(slot)
        finally:
            with self.condition:
                self.changing = False
                self._notify()

    def _admit(self, slot: _Slot) -> bool:
        provider = slot.runtime
        assert provider is not None
        while True:
            device = self._sample()["devices"][0]
            # GTE's strict release protocol requires identity for every GPU process.
            if reason := self._blocked(slot):
                raise RuntimeError(reason)
            needed = slot.spec.budget_mib + self.reserve
            if needed <= device["free_mib"]:
                break
            if needed > device["total_mib"]:
                raise RuntimeError("GPU_BUDGET_IMPOSSIBLE")
            with self.condition:
                victim = self._victim()
            if victim is None:
                return False
            self._release(victim)
        with self.condition:
            slot.state, slot.generation = "LOADING", uuid.uuid4().hex
            self._notify()
        try:
            provider.start()
            sample = self._sample()
            if not provider.pid or not any(p["pid"] == provider.pid for p in sample["processes"]):
                raise RuntimeError("GPU_PID_UNCONFIRMED")
            if sample["devices"][0]["free_mib"] < self.reserve:
                raise RuntimeError("GPU_RESERVE_EXCEEDED")
        except Exception as exc:
            with self.condition:
                slot.state, slot.error = "FAILED", type(exc).__name__
            if provider.pid is not None:
                try:
                    provider.drain()
                except Exception:
                    # A failed start may never serve /slots; reclaiming the process matters more than drain proof.
                    pass
                provider.release()
            raise
        with self.condition:
            slot.state = "READY"
        return True

    @contextmanager
    def lease(self, instance: str, *, timeout: float = 300) -> Iterator[Provider]:
        deadline = time.monotonic() + timeout
        with self.condition:
            slot = self.slots[instance]
            if slot.spec.disabled_reason or slot.runtime is None:
                raise RuntimeError(slot.spec.disabled_reason or "PROVIDER_UNAVAILABLE")
            task = {"task_id": uuid.uuid4().hex, "instance": instance, "priority": slot.spec.priority}
            self.waiting.append(task)
            self.waiting.sort(key=lambda x: -x["priority"])
            self._notify()
        outcome = "FAILED"
        try:
            while True:
                with self.condition:
                    if slot.state == "FAILED":
                        raise RuntimeError("MODEL_REQUIRES_OPERATOR")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("GPU_QUEUE_TIMEOUT")
                    if self.changing or self.waiting[0] is not task:
                        self.condition.wait(remaining)
                        continue
                    self.changing = True
                try:
                    if slot.state == "READY" and slot.runtime.pid is None:
                        with self.condition:
                            # Process exited or was force-stopped after a decode timeout:
                            # recycle to SUSPENDED so _admit() cleanly reloads it instead of
                            # leaving the slot permanently stuck in FAILED.
                            slot.state = "SUSPENDED"
                            slot.error = None
                    if slot.state == "READY" or self._admit(slot):
                        with self.condition:
                            self.waiting.remove(task)
                            slot.active.add(task["task_id"])
                        break
                finally:
                    with self.condition:
                        self.changing = False
                        self._notify()
                with self.condition:
                    self.condition.wait(min(1, max(0, deadline - time.monotonic())))
            yield slot.runtime
            outcome = "SUCCEEDED"
        finally:
            with self.condition:
                if task in self.waiting:
                    self.waiting.remove(task)
                else:
                    slot.active.remove(task["task_id"])
                    slot.last_used = time.time()
                    if slot.state == "READY" and slot.runtime.pid is None:
                        slot.state = "SUSPENDED"
                self.history.append({**task, "status": outcome, "finished_at": time.time()})
                self._notify()

    def infer(self, instance: str, text: str, *, timeout: float = 300) -> object:
        with self.lease(instance, timeout=timeout) as provider:
            return provider.infer(text)

    def cancel(self, instance: str) -> None:
        """Interrupt an in-flight generation for a leased model (abort, not release)."""
        with self.condition:
            slot = self.slots[instance]
            provider = slot.runtime
        if provider is not None and hasattr(provider, "cancel_active"):
            provider.cancel_active()
