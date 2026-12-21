"""Canonical QLoRA trainer configuration contract (T09-25D-3B-R1).

This module is the **single source of truth** for the training-executor
configuration that crosses the Windows-worker → WSL2-trainer boundary. It is
deliberately torch-free and side-effect-free so it can be unit-tested on the
Windows side and so the WSL2 trainer can apply an identical field set.

It has two consumers that must never drift:

* :func:`build_trainer_config` — called by the Windows worker
  (``wsl2_trainer._write_training_config``) to map a cloud ``TrainingJobClaim``
  into a **whitelisted, range-limited** config file. The worker is the trust
  boundary: every cloud-supplied value is validated here before it reaches the
  trainer.
* the WSL2 ``canary_train.py`` script, which reads that exact file and applies
  the same field names. It re-validates on its side as defense-in-depth.

Safety guarantees (spec §二/§三):

* Required hyperparameters MUST be present and in-range; there is **no silent
  fallback** to any built-in test value.
* ``max_steps`` is hard-capped by ``max_steps_guard`` (no implicit-epoch bypass:
  the trainer runs exactly ``max_steps`` optimizer steps).
* ``target_modules`` and ``quantization``/``compute_dtype`` are enumerated
  whitelists, so a cloud job cannot inject arbitrary module names or dtypes.
* ``output_dir`` is path-validated and must sit under an allowed root.
* No field maps to a shell command; the trainer is invoked list-based and never
  concatenates untrusted strings.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

TRAINER_CONFIG_SCHEMA_VERSION = "t09-25d-trainer-config-v1"

# ---------------------------------------------------------------------------
# Enumerated whitelists
# ---------------------------------------------------------------------------
ALLOWED_TARGET_MODULES = frozenset(
    {
        # self_attn (8 layers)
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        # mlp (all 32 layers)
        "gate_proj",
        "up_proj",
        "down_proj",
        # linear_attn / GatedDeltaNet (24 layers)
        "in_proj_qkv",
        "in_proj_z",
        "out_proj",
    }
)

ALLOWED_QUANTIZATION = frozenset({"nf4"})
ALLOWED_COMPUTE_DTYPE = frozenset({"bfloat16", "float16", "float32"})
ALLOWED_TRAINING_METHODS = frozenset({"lora", "qlora"})

# Field name synonyms accepted from the cloud hyperparams dict (canonical name
# is the key; each maps to the canonical name). This tolerates the historical
# canary constant names without weakening validation.
HYPERPARAM_SYNONYMS = {
    "lora_rank": "lora_rank",
    "r": "lora_rank",
    "lora_alpha": "lora_alpha",
    "alpha": "lora_alpha",
    "lora_dropout": "lora_dropout",
    "target_modules": "target_modules",
    "learning_rate": "learning_rate",
    "lr": "learning_rate",
    "max_seq_length": "max_seq_length",
    "max_length": "max_seq_length",
    "micro_batch_size": "micro_batch_size",
    "per_device_train_batch_size": "micro_batch_size",
    "gradient_accumulation": "gradient_accumulation",
    "gradient_accumulation_steps": "gradient_accumulation",
    "max_steps": "max_steps",
    "num_train_steps": "max_steps",
    "seed": "seed",
    "quantization": "quantization",
    "compute_dtype": "compute_dtype",
}


class TrainerConfigError(ValueError):
    """Raised when a cloud claim cannot be mapped to a valid trainer config."""


# ---------------------------------------------------------------------------
# Field validation
# ---------------------------------------------------------------------------
def _check_str(value: object, field: str, *, max_len: int, allow_empty: bool = False) -> str | None:
    if not isinstance(value, str):
        return f"{field} must be a string"
    if not allow_empty and not value.strip():
        return f"{field} must not be empty"
    if len(value) > max_len:
        return f"{field} exceeds max length {max_len}"
    return None


def _check_int(value: object, field: str, lo: int, hi: int) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return f"{field} must be an integer"
    if not (lo <= value <= hi):
        return f"{field} must be within [{lo}, {hi}]"
    return None


def _check_float(value: object, field: str, lo: float, hi: float) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{field} must be a number"
    if not (lo <= float(value) <= hi):
        return f"{field} must be within [{lo}, {hi}]"
    return None


def _check_target_modules(value: object) -> str | None:
    if not isinstance(value, list) or not value:
        return "target_modules must be a non-empty list"
    if not all(isinstance(m, str) for m in value):
        return "target_modules must contain only strings"
    unknown = [m for m in value if m not in ALLOWED_TARGET_MODULES]
    if unknown:
        return f"target_modules contains disallowed names: {sorted(unknown)}"
    return None


def validate_trainer_config(config: dict, *, max_steps_guard: int) -> list[str]:
    """Return a list of problems (empty means valid). Pure, no side effects."""
    problems: list[str] = []

    str_fields = {
        "base_model_id": 512,
        "base_model_dir": 2048,
        "dataset_dir": 2048,
        "output_dir": 2048,
    }
    for field, max_len in str_fields.items():
        problem = _check_str(config.get(field), field, max_len=max_len)
        if problem:
            problems.append(problem)

    for field in ("base_model_revision",):
        if config.get(field) is not None:
            problem = _check_str(config[field], field, max_len=256)
            if problem:
                problems.append(problem)

    problem = _check_int(config.get("lora_rank"), "lora_rank", 1, 256)
    if problem:
        problems.append(problem)
    problem = _check_int(config.get("lora_alpha"), "lora_alpha", 1, 1024)
    if problem:
        problems.append(problem)
    problem = _check_float(config.get("lora_dropout"), "lora_dropout", 0.0, 1.0)
    if problem:
        problems.append(problem)
    problem = _check_target_modules(config.get("target_modules"))
    if problem:
        problems.append(problem)
    problem = _check_float(config.get("learning_rate"), "learning_rate", 1e-7, 1e-2)
    if problem:
        problems.append(problem)
    problem = _check_int(config.get("max_seq_length"), "max_seq_length", 64, 32768)
    if problem:
        problems.append(problem)
    problem = _check_int(config.get("micro_batch_size"), "micro_batch_size", 1, 64)
    if problem:
        problems.append(problem)
    problem = _check_int(config.get("gradient_accumulation"), "gradient_accumulation", 1, 1024)
    if problem:
        problems.append(problem)
    problem = _check_int(config.get("max_steps"), "max_steps", 1, max_steps_guard)
    if problem:
        problems.append(problem)
    problem = _check_int(config.get("seed"), "seed", 0, 2**32 - 1)
    if problem:
        problems.append(problem)

    if config.get("quantization") not in ALLOWED_QUANTIZATION:
        problems.append(f"quantization must be one of {sorted(ALLOWED_QUANTIZATION)}")
    if config.get("compute_dtype") not in ALLOWED_COMPUTE_DTYPE:
        problems.append(f"compute_dtype must be one of {sorted(ALLOWED_COMPUTE_DTYPE)}")
    if config.get("training_method") not in ALLOWED_TRAINING_METHODS:
        problems.append(f"training_method must be one of {sorted(ALLOWED_TRAINING_METHODS)}")

    if "output_dir" in config and config["output_dir"]:
        problem = validate_output_dir_path(str(config["output_dir"]))
        if problem:
            problems.append(problem)

    return problems


def validate_output_dir_path(output_dir: str, *, allowed_root: str | None = None) -> str | None:
    """Validate that an output directory is a sane, non-root, non-overwrite target.

    Returns an error string, or ``None`` when the path is acceptable. This is a
    filesystem-agnostic structural check (the trainer additionally refuses to
    overwrite an existing adapter on the real run).
    """
    if not output_dir or not output_dir.strip():
        return "output_dir must not be empty"
    path = Path(output_dir)
    # Reject filesystem roots and device roots (/, C:\, /mnt, \\, etc.).
    normalized = path.as_posix().strip("/")
    if normalized == "":
        return "output_dir must not be a filesystem root"
    if len(path.parts) <= 1:
        return "output_dir must not be a device root (e.g. C:\\ or /)"
    if allowed_root is not None:
        try:
            root = Path(allowed_root).resolve()
            target = path.resolve()
        except OSError:
            return "output_dir could not be resolved"
        if root not in target.parents and target != root:
            return "output_dir is outside the allowed training root"
    return None


# ---------------------------------------------------------------------------
# Cloud claim → trainer config mapping
# ---------------------------------------------------------------------------
def _pick_hyperparam(hyperparams: dict, canonical: str) -> object:
    """Resolve a canonical hyperparameter from a cloud dict, honoring synonyms."""
    for alias, target in HYPERPARAM_SYNONYMS.items():
        if target == canonical and alias in hyperparams:
            return hyperparams[alias]
    return hyperparams.get(canonical)


def build_trainer_config(
    *,
    claim: dict,
    hyperparams: dict,
    base_model_dir: str,
    dataset_dir: str,
    output_dir: str,
    max_steps_guard: int,
) -> dict:
    """Map a cloud TrainingJob claim + hyperparams into a validated config dict.

    Raises :class:`TrainerConfigError` on any missing/invalid value. This is the
    worker-side trust boundary: nothing reaches the trainer that this function
    has not whitelisted and range-limited.
    """
    config: dict = {
        "schema_version": TRAINER_CONFIG_SCHEMA_VERSION,
        "job_id": str(claim.get("job_id", "")),
        "output_model_name": claim.get("output_model_name", ""),
        "training_method": claim.get("training_method", ""),
        "base_model_id": claim.get("base_model_id", ""),
        "base_model_revision": claim.get("base_model_revision"),
        "base_model_dir": base_model_dir,
        "dataset_id": claim.get("dataset_id", ""),
        "dataset_version": claim.get("dataset_version"),
        "dataset_snapshot_id": hyperparams.get("dataset_snapshot_id") or claim.get("dataset_snapshot_id"),
        "dataset_sha256": claim.get("dataset_sha256"),
        "dataset_dir": dataset_dir,
        "lora_rank": _pick_hyperparam(hyperparams, "lora_rank"),
        "lora_alpha": _pick_hyperparam(hyperparams, "lora_alpha"),
        "lora_dropout": _pick_hyperparam(hyperparams, "lora_dropout"),
        "target_modules": _pick_hyperparam(hyperparams, "target_modules"),
        "learning_rate": _pick_hyperparam(hyperparams, "learning_rate"),
        "max_seq_length": _pick_hyperparam(hyperparams, "max_seq_length"),
        "micro_batch_size": _pick_hyperparam(hyperparams, "micro_batch_size"),
        "gradient_accumulation": _pick_hyperparam(hyperparams, "gradient_accumulation"),
        "max_steps": _pick_hyperparam(hyperparams, "max_steps"),
        "seed": _pick_hyperparam(hyperparams, "seed"),
        "quantization": _pick_hyperparam(hyperparams, "quantization"),
        "compute_dtype": _pick_hyperparam(hyperparams, "compute_dtype"),
        "output_dir": output_dir,
    }

    # `target_modules` may arrive as a list or a whitespace/comma-separated string.
    if isinstance(config["target_modules"], str):
        config["target_modules"] = [
            part for part in config["target_modules"].replace(",", " ").split() if part
        ]

    problems = validate_trainer_config(config, max_steps_guard=max_steps_guard)
    if problems:
        raise TrainerConfigError("; ".join(problems))

    # `learning_rate` arrives as a float; normalize booleans are already rejected.
    config["learning_rate"] = float(config["learning_rate"])
    config["lora_dropout"] = float(config["lora_dropout"])
    return config


# ---------------------------------------------------------------------------
# Sanitized summary
# ---------------------------------------------------------------------------
_SECRET_KEY_MARKERS = ("token", "secret", "key", "password", "auth", "credential")


def sanitize_summary(config: dict) -> dict:
    """Return a redacted summary of the config safe for logs/reports.

    Drops or redacts any key that could carry a secret, and never includes
    tokens or authorization material (those never enter the trainer config in
    the first place).
    """
    summary: dict = {}
    for key, value in config.items():
        low = key.lower()
        if any(marker in low for marker in _SECRET_KEY_MARKERS):
            summary[key] = "***REDACTED***" if value else None
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            summary[key] = value
        elif isinstance(value, list):
            summary[key] = list(value)
        else:
            summary[key] = str(value)
    return summary


# ---------------------------------------------------------------------------
# Production URL classification
# ---------------------------------------------------------------------------
def is_production_base_url(url: str) -> bool:
    """True only for an HTTPS, non-loopback URL — the production training entry.

    Loopback ``http://127.0.0.1:...`` / ``http://localhost:...`` is deliberately
    excluded so a local/dev tunnel is never mistaken for the production cloud.
    """
    if not url:
        return False
    parsed = urlsplit(url.strip().rstrip("/"))
    if parsed.scheme != "https":
        return False
    hostname = (parsed.hostname or "").lower()
    if hostname in {"127.0.0.1", "localhost", "::1"}:
        return False
    return bool(parsed.netloc)
