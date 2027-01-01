"""Local, non-elevated GPU pool runner and read-only status client."""

import argparse
import hashlib
import io
import json
import os
import time
import uuid
import wave
from pathlib import Path

from pydantic import TypeAdapter

from apps.local_model_worker.gpu_local_providers import (
    GteProvider,
    QwenProvider,
    lumine_startup,
    private_directory,
)
from apps.local_model_worker.gpu_manager import gpu_status, windows_process_identity
from apps.local_model_worker.gpu_pool import ModelSpec, MultiModelManager, core_status
from apps.local_model_worker.gpu_supervisor_control import current_token_identity
from apps.local_model_worker.gpu_tts_provider import VoiceDesignProvider
from apps.local_model_worker.private_file import PrivateSingleInstanceLock

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def catalog(*, windows_cloud: bool = False) -> list[ModelSpec]:
    rows = json.loads((CONFIGS / "gpu-pool-5090.json").read_bytes())
    if windows_cloud:
        override = json.loads((CONFIGS / "gpu-pool-5090-windows-cloud.json").read_bytes())
        qwen = next(row for row in rows if row["model_instance_id"] == "qwen-test")
        qwen["weights"] = override["weights"]
        qwen["launch"].update(model_sha256=override["model_sha256"], ctx_size=override["ctx_size"])
    return TypeAdapter(list[ModelSpec]).validate_python(rows)


def create_pool(
    root: Path, specs: list[ModelSpec], *, supports_scoped_stop: bool = False,
) -> tuple[MultiModelManager, Path]:
    run_id = uuid.uuid4().hex
    directory = private_directory(root / run_id)
    previous = {}
    owner = windows_process_identity(os.getpid())

    def publish(snapshot: dict) -> None:
        snapshot.update(run_id=run_id, updated_at=time.time(), elevated=False, owner_pid=os.getpid(),
                        owner_identity=owner, supports_scoped_stop=supports_scoped_stop)
        temp = directory / "status.tmp"
        temp.write_text(json.dumps(snapshot), encoding="utf-8")
        os.replace(temp, root / "status.json")
        with (directory / "events.jsonl").open("a", encoding="utf-8") as out:
            for row in snapshot["models"]:
                name = row["model_instance_id"]
                mark = (row["state"], row["generation"], row["active_requests"])
                if previous.get(name) != mark:
                    previous[name] = mark
                    out.write(json.dumps({"timestamp": snapshot["updated_at"], "instance": name,
                                          "state": mark[0], "generation": mark[1], "requests": mark[2],
                                          "pid": row["pid"], "gpu": snapshot["gpu"],
                                          "release": row["last_release"], "error": row["error"]}) + "\n")

    pool = MultiModelManager(gpu_status, publish=publish)
    for spec in specs:
        provider = None
        if not spec.disabled_reason:
            path = private_directory(directory / spec.model_instance_id)
            if spec.provider == "gte-manager":
                provider = GteProvider(spec, path, CONFIGS)
            elif spec.provider == "llama.cpp":
                provider = QwenProvider(spec, path)
            elif spec.provider == "qwen3-tts":
                provider = VoiceDesignProvider(spec, path)
        pool.register(spec, provider)
    pool.refresh()
    return pool, directory


def run(root: Path, sequence: list[str], text: str | None) -> None:
    specs = catalog()
    selected = {s.model_instance_id for s in specs if not s.disabled_reason}
    if not set(sequence) <= selected:
        raise ValueError("UNKNOWN_OR_DISABLED_INSTANCE")
    pool, directory = create_pool(root, specs)
    print(json.dumps({"run_id": directory.name, "elevated": False}), flush=True)
    try:
        for index, name in enumerate(sequence):
            spec = pool.slots[name].spec
            prompt = text or {"llm": "Reply with only the sum of 19 and 23.",
                              "embedding": "WMTEWI GPU scheduling",
                              "tts": "你好，今天的模型切换测试完成了。"}[spec.model_type]
            result = pool.infer(name, prompt, timeout=60)
            if isinstance(result, bytes):
                output = directory / f"speech-{index}.wav"
                output.write_bytes(result)
                with wave.open(io.BytesIO(result)) as audio:
                    value = {"path": str(output), "sample_rate": audio.getframerate(),
                             "frames": audio.getnframes(), "sha256": hashlib.sha256(result).hexdigest()}
            elif isinstance(result, list):
                value = {"dimensions": len(result)}
            else:
                value = result
            print(json.dumps({"instance": name, "result": value}), flush=True)
    finally:
        failures = []
        for name in pool.slots:
            if pool.status(name)["models"][0]["state"] == "READY":
                try:
                    pool.release(name)
                except Exception as exc:  # noqa: BLE001 - attempt all owned releases before reporting failures
                    failures.append(exc)
        if failures:
            raise ExceptionGroup("MODEL_RELEASE_FAILED", failures)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", "detail", "status", "core-status", "run", "vision-plan"])
    parser.add_argument("instances", nargs="*")
    parser.add_argument("--text")
    args = parser.parse_args()
    if args.action == "vision-plan":
        print(json.dumps(lumine_startup(next(s for s in catalog() if s.provider == "sash"))))
        return
    if args.action in {"list", "detail"}:
        specs = catalog()
        if args.action == "detail":
            if len(args.instances) != 1:
                parser.error("detail requires one model_instance_id")
            specs = [s for s in specs if s.model_instance_id == args.instances[0]]
            if not specs:
                parser.error("unknown model_instance_id")
        print(json.dumps([s.model_dump(mode="json") for s in specs]))
        return
    root = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU"
    if args.action in {"status", "core-status"}:
        path = root / "status.json"
        if not path.is_file():
            parser.error("no pool snapshot; use list for registered instances")
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        try:
            live = list(windows_process_identity(snapshot["owner_pid"])) == snapshot.get("owner_identity")
        except (OSError, RuntimeError):
            live = False
        devices = gpu_status()["devices"]
        snapshot["client_elevated"] = current_token_identity()[1]
        snapshot["live_gpu"] = devices
        snapshot["owner_live"] = live
        if args.instances:
            snapshot["models"] = [s for s in snapshot["models"] if s["model_instance_id"] in args.instances]
        if args.action == "core-status":
            if len(devices) != 1:
                raise RuntimeError("ONE_GPU_REQUIRED")
            snapshot["gpu"] = {**devices[0], "sampled_at": time.time()}
            snapshot = core_status(snapshot)
            snapshot["owner_live"] = live
            if not live:
                for model in snapshot["models"]:
                    model["available"] = False
                    model["loaded"] = None
        print(json.dumps(snapshot))
        return
    if not args.instances or current_token_identity()[1]:
        parser.error("run requires instance IDs and a non-elevated local session")
    private_directory(root)
    lock = PrivateSingleInstanceLock(root / "pool.lock")
    if not lock.acquire():
        raise RuntimeError("GPU_POOL_BUSY")
    try:
        run(root, args.instances, args.text)
    finally:
        lock.release()


if __name__ == "__main__":
    main()
