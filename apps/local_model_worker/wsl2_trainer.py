"""WSL2 QLoRA trainer integration (T09-25D).

Invokes the validated ``canary_train.py`` trainer inside the WSL2 distro using
**list-based argument passing only** — never shell string concatenation. The
training configuration is written to a JSON file inside the whitelisted training
root and passed by path, so no untrusted value ever reaches a shell.

This module is deliberately split into two layers:

* :func:`build_wsl_command` — a pure function (unit-testable, no side effects)
  that returns the exact ``wsl.exe`` argv.
* :func:`run_wsl2_trainer` — a thin subprocess wrapper guarded by ``training_enabled``.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from apps.local_model_worker.training_config import TrainingConfig
from apps.local_model_worker.trainer_config import TrainerConfigError, build_trainer_config


@dataclass
class Wsl2TrainerResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    adapter_dir: Path | None = None
    metrics: dict = field(default_factory=dict)
    ok: bool = False
    error_category: str | None = None


def build_wsl_command(
    *,
    distro: str,
    python: str,
    trainer_script: str,
    config_path: str,
    output_dir: str,
) -> list[str]:
    """Return the ``wsl.exe`` argv list. No shell, no string interpolation of
    untrusted values into a command line — every argument stays its own list
    element so WSL's ``--exec`` receives them verbatim."""
    return [
        "wsl.exe",
        "-d",
        distro,
        "--exec",
        python,
        trainer_script,
        "--config",
        config_path,
        "--output-dir",
        output_dir,
    ]


def _windows_to_wsl(path: str | Path) -> str:
    """Convert a Windows path like ``D:/foo/bar`` to the WSL2 path ``/mnt/d/foo/bar``.

    Pure and deterministic; used only to express local paths inside the config
    JSON that the WSL2 trainer will read.
    """
    text = str(path).replace("\\", "/")
    if len(text) >= 2 and text[1] == ":":
        return "/mnt/" + text[0].lower() + text[2:]
    return text


def _write_training_config(config: TrainingConfig, job_config: dict, claim: dict) -> Path:
    """Map a cloud claim + hyperparams into a whitelisted, range-limited config
    file inside the training root. Raises on invalid/incomplete cloud params so
    a bad job is rejected BEFORE any trainer is spawned."""
    job_id = str(claim["job_id"])
    output_dir = config.output_dir / job_id
    payload = build_trainer_config(
        claim=claim,
        hyperparams=job_config,
        base_model_dir=_windows_to_wsl(config.base_model_dir),
        dataset_dir=_windows_to_wsl(config.dataset_dir),
        output_dir=_windows_to_wsl(output_dir),
        max_steps_guard=config.max_steps_guard,
    )
    config_path = config.training_root / "runtime" / f"{job_id}.config.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return config_path


def _parse_progress_line(line: str, metrics: dict) -> None:
    """Best-effort parse of trainer stdout lines like
    ``{"step": 10, "loss": 2.1, "lr": 0.0001}`` into the metrics dict."""
    line = line.strip()
    if not line.startswith("{"):
        return
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return
    for key in ("step", "loss", "learning_rate", "grad_norm", "elapsed_seconds"):
        if key in obj:
            metrics[key] = obj[key]


async def run_wsl2_trainer(
    config: TrainingConfig,
    *,
    job_config: dict,
    claim: dict,
    timeout_seconds: int | None = None,
) -> Wsl2TrainerResult:
    """Run the trainer. Refuses to run unless ``training_enabled`` is True."""
    if not config.training_enabled:
        return Wsl2TrainerResult(
            exit_code=-1,
            ok=False,
            error_category="TRAINING_DISABLED",
            stderr="training_enabled=False; refusing to execute trainer",
        )
    if not shutil.which("wsl.exe"):
        return Wsl2TrainerResult(exit_code=-1, ok=False, error_category="WSL_UNAVAILABLE")

    try:
        config_path = _write_training_config(config, job_config, claim)
    except TrainerConfigError as exc:
        return Wsl2TrainerResult(exit_code=-1, ok=False, error_category="TRAINER_CONFIG_INVALID", stderr=str(exc))

    job_id = str(claim["job_id"])
    output_dir = config.output_dir / job_id
    argv = build_wsl_command(
        distro=config.wsl_distro,
        python=config.wsl_python,
        trainer_script=config.wsl_trainer_script,
        config_path=config_path.as_posix(),
        output_dir=output_dir.as_posix(),
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(config.training_root),
        )
    except OSError as exc:
        return Wsl2TrainerResult(exit_code=-1, ok=False, error_category="WSL_SPAWN_FAILED", stderr=str(exc))

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return Wsl2TrainerResult(exit_code=-1, ok=False, error_category="TRAINING_TIMEOUT")

    stdout = stdout_bytes.decode("utf-8", errors="replace")
    stderr = stderr_bytes.decode("utf-8", errors="replace")
    metrics: dict = {}
    for line in stdout.splitlines():
        _parse_progress_line(line, metrics)

    ok = proc.returncode == 0
    adapter_dir = output_dir if ok else None
    return Wsl2TrainerResult(
        exit_code=proc.returncode,
        stdout=stdout,
        stderr=stderr,
        adapter_dir=adapter_dir,
        metrics=metrics,
        ok=ok,
        error_category=None if ok else "TRAINER_NONZERO_EXIT",
    )
