import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from apps.local_model_worker.gpu_pool import ModelSpec, MultiModelManager, core_status


class Device:
    def __init__(self):
        self.used = {999: 2}
        self.events = []

    def inventory(self):
        used = sum(self.used.values())
        return {"devices": [{"uuid": "GPU-test", "used_mib": used, "free_mib": 12 - used,
                             "total_mib": 12}], "processes": [{"pid": pid} for pid in self.used]}


class Fake:
    def __init__(self, device, number, size):
        self.device, self.number, self.size = device, number, size
        self.pid = None

    def start(self):
        self.pid = self.number
        self.device.used[self.pid] = self.size
        self.device.events.append((self.pid, "start"))

    def drain(self):
        self.device.events.append((self.pid, "drain"))

    def release(self):
        self.device.events.append((self.pid, "release"))
        del self.device.used[self.pid]
        self.pid = None

    def infer(self, text):
        if text == "fail":
            raise ValueError("infer")
        return text


def register(pool, device, name, pid, size=6, **kw):
    spec = ModelSpec(model_id=name, model_type="llm", model_instance_id=name, provider="fake",
                     weights=Path.cwd(), launch={}, budget_mib=size, **kw)
    pool.register(spec, Fake(device, pid, size))


def test_switches_only_idle_owned_models_and_releases_failed_inference_lease():
    device = Device()
    pool = MultiModelManager(device.inventory, reserve_mib=1)
    register(pool, device, "a", 1)
    register(pool, device, "b", 2)
    with pytest.raises(ValueError, match="infer"):
        pool.infer("a", "fail")
    first = pool.status("a")["models"][0]
    assert first["active_requests"] == 0 and first["last_used"]
    assert pool.infer("b", "second") == "second"
    assert device.events == [(1, "start"), (1, "drain"), (1, "release"), (2, "start")]
    pool.infer("a", "reload")
    assert pool.status("a")["models"][0]["generation"] != first["generation"]
    assert device.used == {999: 2, 1: 6}


def test_waiting_priority_and_busy_model_are_respected():
    device = Device()
    queued = threading.Event()
    pool = MultiModelManager(device.inventory, 1,
                             lambda s: queued.set() if len(s["queue"]) == 2 else None)
    register(pool, device, "busy", 1)
    register(pool, device, "low", 2, priority=1)
    register(pool, device, "high", 3, priority=5)
    with ThreadPoolExecutor(2) as executor:
        with pool.lease("busy"):
            low = executor.submit(pool.infer, "low", "low", timeout=5)
            high = executor.submit(pool.infer, "high", "high", timeout=5)
            assert queued.wait(2)
            assert pool.status("busy")["models"][0]["active_requests"] == 1
            with pytest.raises(RuntimeError, match="BUSY"):
                pool.release("busy")
        assert high.result(5) == "high" and low.result(5) == "low"
    assert [pid for pid, event in device.events if event == "start"] == [1, 3, 2]


def test_pinned_and_external_memory_are_not_reclaimed_on_timeout():
    device = Device()
    pool = MultiModelManager(device.inventory, reserve_mib=1)
    register(pool, device, "pin", 1, retention="pinned")
    register(pool, device, "wait", 2, size=4)
    pool.infer("pin", "pin")
    with pytest.raises(TimeoutError, match="GPU_QUEUE_TIMEOUT"):
        pool.infer("wait", "wait", timeout=0.03)
    assert not pool.status()["queue"] and device.events == [(1, "start")]


def test_incomplete_gte_baseline_does_not_evict_other_models_or_expose_launch_paths():
    device = Device()
    pool = MultiModelManager(device.inventory, 1)
    register(pool, device, "llm", 1)
    pool.infer("llm", "request")
    spec = ModelSpec(model_id="gte", model_type="embedding", model_instance_id="gte",
                     provider="gte-manager", weights=Path.cwd(), launch={}, budget_mib=8)
    pool.register(spec, Fake(device, 2, 8))
    with pytest.raises(RuntimeError, match="GTE_GPU_RELEASE_BASELINE_UNCONFIRMED"):
        pool.infer("gte", "embedding")
    report = core_status(pool.status())
    assert device.events == [(1, "start")]
    assert report["models"][0]["loaded"] and not report["models"][1]["available"]
    assert all("weights" not in row and "launch" not in row for row in report["models"])
    assert report["recent_tasks"][-1]["status"] == "FAILED"


def test_rejects_reserved_and_duplicate_ports():
    device = Device()
    pool = MultiModelManager(device.inventory)
    with pytest.raises(ValueError, match="RESERVED_PORT"):
        register(pool, device, "prod", 1, port=25110)
    register(pool, device, "a", 1, port=25112)
    with pytest.raises(ValueError, match="DUPLICATE"):
        register(pool, device, "b", 2, port=25112)


def test_exited_ready_provider_is_recycled_and_reloaded_on_next_lease():
    device = Device()
    pool = MultiModelManager(device.inventory, reserve_mib=1)
    register(pool, device, "a", 1)
    assert pool.infer("a", "first") == "first"
    with pytest.raises(TimeoutError, match="stalled generation"):
        with pool.lease("a") as provider:
            del device.used[provider.pid]
            provider.pid = None
            raise TimeoutError("stalled generation")
    suspended = pool.status("a")["models"][0]
    assert suspended["state"] == "SUSPENDED"
    assert suspended["pid"] is None and suspended["active_requests"] == 0
    assert pool.infer("a", "recovered") == "recovered"
    assert pool.status("a")["models"][0]["state"] == "READY"
    assert [e for e in device.events if e == (1, "start")] == [(1, "start"), (1, "start")]


def test_idle_unload_seconds_defaults_to_none_and_is_reported():
    device = Device()
    pool = MultiModelManager(device.inventory)
    register(pool, device, "inherit", 1)
    register(pool, device, "resident", 2, idle_unload_seconds=3600)
    rows = {m["model_instance_id"]: m for m in pool.status()["models"]}
    assert rows["inherit"]["idle_unload_seconds"] is None
    assert rows["resident"]["idle_unload_seconds"] == 3600


def test_idle_unload_seconds_rejects_negative():
    device = Device()
    pool = MultiModelManager(device.inventory)
    with pytest.raises(ValueError):
        register(pool, device, "bad", 1, idle_unload_seconds=-1)


def test_failed_start_releases_process_even_when_drain_cannot_reach_it():
    device = Device()
    pool = MultiModelManager(device.inventory, reserve_mib=1)
    register(pool, device, "a", 1)
    provider = pool.slots["a"].runtime

    def wedged_start():
        Fake.start(provider)
        raise RuntimeError("MODEL_STARTUP_TIMEOUT")

    def unreachable_drain():
        raise RuntimeError("slots 503")

    provider.start, provider.drain = wedged_start, unreachable_drain
    with pytest.raises(RuntimeError, match="MODEL_STARTUP_TIMEOUT"):
        pool.infer("a", "hello")
    assert device.events == [(1, "start"), (1, "release")]
    assert device.used == {999: 2} and provider.pid is None