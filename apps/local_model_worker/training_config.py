"""Training worker configuration (T09-25D).

The training executor is **explicitly opt-in**: ``training_enabled`` defaults to
``False`` and every path used for training/adapters/datasets must live under a
single whitelisted ``training_root``. This module exists so the worker can never
accidentally enable production training or read/write outside its approved
directory just because a config key was added.

Environment variables (all prefixed ``INABA_``) override JSON values. The most
important one is ``INABA_TRAINING_ENABLED`` (accepted: ``1/true/yes/on``).
"""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

TRUTHY = {"1", "true", "yes", "on"}


def _as_bool(value: str | bool | None) -> bool:
    if isinstance(value, bool):
        return value
    return (value or "").strip().lower() in TRUTHY


class TrainingConfig(BaseModel):
    # Master gate. Defaults to False and must be explicitly enabled.
    training_enabled: bool = False

    worker_id: str = Field(
        default="windows-rtx5090-01",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    cloud_base_url: str = ""

    # Path whitelist: every training-related path must be under this root.
    training_root: Path = Path("D:/inaba-local-model/training")
    dataset_dir: Path = Path("D:/inaba-local-model/training/datasets")
    output_dir: Path = Path("D:/inaba-local-model/training/adapters")

    # WSL2 execution. Argument passing is list-based (never shell-concatenated);
    # these are the *Linux-side* paths/identifiers used inside the distro.
    wsl_distro: str = "Ubuntu-24.04"
    wsl_python: str = "python3"
    wsl_trainer_script: str = "/mnt/d/inaba-local-model/training/canary_train.py"
    wsl_workdir: str = "/mnt/d/inaba-local-model/training"

    # Base model identity expected from the cloud claim.
    base_model_id: str = ""
    base_model_revision: str | None = None
    # Local (read-only) weights directory for the base model. This is an input
    # dependency, NOT a training output, so it is deliberately excluded from the
    # training_root write whitelist below.
    base_model_dir: Path = Path(
        "D:/AIGC/models/Qwen3.5-9B/hf/c202236235762e1c871ad0ccb60c8ee5ba337b9a"
    )

    # Resource gates.
    gpu_min_free_vram_mb: int = Field(default=24576, ge=0)
    gpu_max_util_percent: int = Field(default=95, ge=0, le=100)
    gpu_required: bool = True

    # Hard safety ceilings independent of any cloud-supplied config.
    max_steps_guard: int = Field(default=500, ge=1)
    max_runtime_seconds: int = Field(default=14400, ge=1)
    adapter_max_size_bytes: int = Field(default=2_000_000_000, ge=1)

    # Lease / reporting cadence (used to renew the claim via /progress).
    heartbeat_interval_seconds: int = Field(default=30, ge=5, le=3600)

    # Which training method this worker will accept.
    allowed_training_methods: list[str] = Field(default_factory=lambda: ["qlora", "lora"])
    training_mode: str = "real"  # the worker only ever runs real training

    @field_validator("cloud_base_url")
    @classmethod
    def validate_cloud_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return value
        parsed = urlsplit(value)
        local_http = parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
        if (
            (parsed.scheme != "https" and not local_http)
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("cloud_base_url must be HTTPS (HTTP allowed only for loopback tests)")
        return value

    @model_validator(mode="after")
    def validate_paths_under_root(self) -> "TrainingConfig":
        root = self.training_root.expanduser().resolve()
        for name, path in (
            ("dataset_dir", self.dataset_dir),
            ("output_dir", self.output_dir),
        ):
            resolved = path.expanduser().resolve()
            if root not in resolved.parents and resolved != root:
                raise ValueError(f"{name} must be under training_root whitelist")
        return self


def load_training_config(path: Path | None = None, *, base: dict | None = None) -> TrainingConfig:
    """Load training config from an optional JSON file, then overlay env vars.

    ``base`` lets callers seed values from an already-loaded :class:`WorkerConfig`.
    """
    raw: dict = dict(base or {})
    if path is not None:
        config_path = path.expanduser().resolve()
        if config_path.is_file() and config_path.suffix.lower() == ".json":
            raw.update(json.loads(config_path.read_text(encoding="utf-8")))

    env = {key: value for key, value in os.environ.items() if key.startswith("INABA_")}
    env_map = {
        "INABA_TRAINING_ENABLED": "training_enabled",
        "INABA_WORKER_ID": "worker_id",
        "INABA_CLOUD_BASE_URL": "cloud_base_url",
        "INABA_TRAINING_ROOT": "training_root",
        "INABA_TRAINING_DATASET_DIR": "dataset_dir",
        "INABA_TRAINING_OUTPUT_DIR": "output_dir",
        "INABA_WSL_DISTRO": "wsl_distro",
        "INABA_WSL_PYTHON": "wsl_python",
        "INABA_WSL_TRAINER_SCRIPT": "wsl_trainer_script",
        "INABA_WSL_WORKDIR": "wsl_workdir",
        "INABA_TRAINING_BASE_MODEL_ID": "base_model_id",
        "INABA_TRAINING_BASE_MODEL_REVISION": "base_model_revision",
        "INABA_TRAINING_BASE_MODEL_DIR": "base_model_dir",
        "INABA_GPU_MIN_FREE_VRAM_MB": "gpu_min_free_vram_mb",
        "INABA_GPU_MAX_UTIL_PERCENT": "gpu_max_util_percent",
        "INABA_GPU_REQUIRED": "gpu_required",
        "INABA_TRAINING_MAX_STEPS_GUARD": "max_steps_guard",
        "INABA_TRAINING_MAX_RUNTIME_SECONDS": "max_runtime_seconds",
        "INABA_TRAINING_ADAPTER_MAX_SIZE_BYTES": "adapter_max_size_bytes",
        "INABA_TRAINING_HEARTBEAT_INTERVAL_SECONDS": "heartbeat_interval_seconds",
    }
    for env_key, field in env_map.items():
        if env_key in env and env.get(env_key) not in (None, ""):
            value = env[env_key]
            if field == "training_enabled":
                raw[field] = _as_bool(value)
            elif field == "gpu_required":
                raw[field] = _as_bool(value)
            else:
                raw[field] = value

    # List-typed env (comma separated).
    if env.get("INABA_TRAINING_ALLOWED_METHODS"):
        raw["allowed_training_methods"] = [
            part.strip() for part in env["INABA_TRAINING_ALLOWED_METHODS"].split(",") if part.strip()
        ]

    config = TrainingConfig.model_validate(raw)
    for field in ("training_root", "dataset_dir", "output_dir", "base_model_dir"):
        value = getattr(config, field)
        if value is not None and not value.is_absolute():
            setattr(config, field, value.resolve())
    return config
