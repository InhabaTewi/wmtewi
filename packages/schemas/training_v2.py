"""T09-25D trainer v2 execution contract (P05B-3F-1Q).

The v2 contract lifts the three immutable v1 caps that blocked formal multi-epoch
fine-tuning, while leaving the validated v1 canary path byte-for-byte intact:

* ``FIXED_TRAINER_MAX_STEPS = 3``          -> ``max_steps_cap`` (default 200, a CAP
  not a forced budget) + ``num_train_epochs`` (default 3) + dataset-driven
  effective steps.
* ``require_fixed_batch`` (micro=1/accum=1) -> micro=1 with gradient accumulation
  up to ``V2_MAX_GRADIENT_ACCUMULATION`` (the formal plan uses accum=2).
* ``checkpoint_policy == "final"``         -> ``{"final", "epoch", "steps"}`` while
  ``artifact_policy`` stays ``final_adapter``.

Everything in this module is deterministic and GPU-free so the contract can be
validated offline and cross-checked worker<->Core before any optimizer step.

The v1 module (:mod:`packages.schemas.training_execution`) is NOT imported or
modified by this module; callers select v1 vs v2 explicitly from the
``schema_version`` discriminator carried by the approved execution document.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping

from packages.schemas.training_batch import normalize_batch_parameters
from packages.schemas.training_parameters import TrainingParameterError, require_lora_dropout
from packages.schemas.training_steps import MAX_TRAINING_STEPS

CONFIG_VERSION_V2 = "wmtewi-training-execution-v2"
TRAINER_CONFIG_SCHEMA_VERSION_V2 = "t09-25d-trainer-config-v2"

V2_DEFAULT_EPOCHS = 3.0
V2_DEFAULT_MAX_STEPS_CAP = 200
V2_MAX_GRADIENT_ACCUMULATION = 8
V2_ALLOWED_GRADIENT_ACCUMULATION = frozenset({1, 2, 4, 8})
V2_ALLOWED_CHECKPOINT_POLICIES = frozenset({"final", "epoch", "steps"})

# Reuse the v1 hyperparameter vocabulary and add the two v2-only keys. Keeping the
# same key names means the v1 ``config_digest``/receipt logic remains authoritative
# for historical jobs; v2 only *adds* keys plus a distinct schema_version marker.
V2_HP_KEYS = (
    "lora_rank", "lora_alpha", "lora_dropout", "target_modules", "learning_rate",
    "max_seq_length", "micro_batch_size", "gradient_accumulation", "effective_batch_size",
    "max_steps", "seed", "quantization", "compute_dtype", "checkpoint_policy", "artifact_policy",
    "num_train_epochs", "max_steps_cap",
)

V2_TARGET_MODULES = frozenset({
    "q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj",
    "in_proj_qkv", "in_proj_z", "out_proj",
})


def _fail(message: str) -> TrainingParameterError:
    return TrainingParameterError(message)


def effective_steps_per_epoch(n_train_samples: int, effective_batch_size: int) -> int:
    """Optimizer steps to cover one full pass, rounding the tail batch UP.

    ``ceil(n / batch)`` keeps the final partial batch (the formal 103-sample set at
    batch 2 -> 52 steps, not 51), so every sample contributes exactly once per epoch.
    """
    if type(n_train_samples) is not int or n_train_samples < 1:
        raise TrainingParameterError("V2_STEPS_INVALID: n_train_samples must be a positive integer")
    if type(effective_batch_size) is not int or effective_batch_size < 1:
        raise TrainingParameterError("V2_STEPS_INVALID: effective_batch_size must be a positive integer")
    return math.ceil(n_train_samples / effective_batch_size)


def compute_effective_steps(
    *,
    n_train_samples: int,
    effective_batch_size: int,
    num_train_epochs: float,
    max_steps_cap: int,
) -> int:
    """Deterministic optimizer-step budget for v2.

    ``min(max_steps_cap, ceil(n_train / effective_batch) * epochs)`` — the cap
    bounds, it does not force; the epoch/batch/dataset combination decides the real
    budget. For 103 samples, batch 2, 3 epochs, cap 200 -> 156 steps.
    """
    if isinstance(num_train_epochs, bool) or not isinstance(num_train_epochs, (int, float)):
        raise TrainingParameterError("V2_STEPS_INVALID: num_train_epochs must be a number")
    if not math.isfinite(float(num_train_epochs)) or not 0.0 < float(num_train_epochs) <= 1000.0:
        raise TrainingParameterError("V2_STEPS_INVALID: num_train_epochs must be finite within (0, 1000]")
    if type(max_steps_cap) is not int or not 1 <= max_steps_cap <= MAX_TRAINING_STEPS:
        raise TrainingParameterError(f"V2_STEPS_INVALID: max_steps_cap must be an integer within [1, {MAX_TRAINING_STEPS}]")
    steps_per_epoch = effective_steps_per_epoch(n_train_samples, effective_batch_size)
    planned = int(math.ceil(steps_per_epoch * float(num_train_epochs)))
    return min(max_steps_cap, max(1, planned))


def resolve_epochs_and_cap(values: Mapping[str, object]) -> tuple[float, int]:
    """Extract ``num_train_epochs``/``max_steps_cap``, tolerating the v1 ``max_steps``
    key as a backwards-compatible alias for the cap. Both keys must agree when both
    are present, so a client can never widen the budget through a stale field."""
    epochs = values.get("num_train_epochs")
    if epochs is None:
        epochs = V2_DEFAULT_EPOCHS
    cap = values.get("max_steps_cap")
    if cap is None:
        cap = values.get("max_steps")
    if cap is None:
        cap = V2_DEFAULT_MAX_STEPS_CAP
    if isinstance(cap, bool) or type(cap) is not int or not 1 <= cap <= MAX_TRAINING_STEPS:
        raise TrainingParameterError(f"V2_CONFIG_INVALID: max_steps_cap must be an integer within [1, {MAX_TRAINING_STEPS}]")
    if values.get("max_steps") is not None and values.get("max_steps_cap") is not None:
        if values["max_steps"] != values["max_steps_cap"]:
            raise TrainingParameterError("V2_CONFIG_CONFLICT: max_steps and max_steps_cap disagree")
    return float(epochs), cap


def requested_steps_v2(
    config: Mapping[str, object],
    *,
    n_train_samples: int,
    guard: int,
) -> int:
    """Return the v2 optimizer-step budget re-derived from the frozen dataset.

    The worker recomputes ``effective_steps`` from the admitted dataset sample
    count and the v2 hyperparameters so it can never trust a client-supplied
    budget. The ``max_steps`` sidecar (and the optional ``effective_steps`` /
    ``num_train_steps`` keys) must agree with the computed value.
    """
    batch = normalize_batch_parameters(config)
    if batch["micro_batch_size"] != 1 or batch["gradient_accumulation"] not in V2_ALLOWED_GRADIENT_ACCUMULATION:
        raise TrainingParameterError(
            "BATCH_CAPABILITY_UNSUPPORTED: v2 requires micro_batch_size=1 and "
            f"gradient_accumulation in {sorted(V2_ALLOWED_GRADIENT_ACCUMULATION)}"
        )
    cap_keys = {name: config[name] for name in ("num_train_epochs", "max_steps_cap") if name in config}
    epochs, cap = resolve_epochs_and_cap(cap_keys)
    if cap > guard:
        raise TrainingParameterError(f"max_steps_cap {cap} exceeds worker guard {guard}")
    effective = compute_effective_steps(
        n_train_samples=n_train_samples,
        effective_batch_size=batch["effective_batch_size"],
        num_train_epochs=epochs,
        max_steps_cap=cap,
    )
    for key in ("max_steps", "num_train_steps", "effective_steps"):
        if config.get(key) is not None and config.get(key) != effective:
            raise TrainingParameterError(f"V2_STEPS_MISMATCH: {key} disagrees with the computed budget")
    return effective


def validate_v2_execution_parameters(values: Mapping[str, object]) -> None:
    """Strict v2 parameter admission (mirrors v1 shape, relaxes batch/step/policy)."""
    require_lora_dropout(dict(values))
    batch = normalize_batch_parameters(values)
    micro, accumulation = batch["micro_batch_size"], batch["gradient_accumulation"]
    if micro != 1:
        raise TrainingParameterError("BATCH_CAPABILITY_UNSUPPORTED: v2 executes one micro-batch of 1")
    if accumulation not in V2_ALLOWED_GRADIENT_ACCUMULATION:
        raise TrainingParameterError(
            "BATCH_CAPABILITY_UNSUPPORTED: v2 gradient_accumulation must be one of "
            f"{sorted(V2_ALLOWED_GRADIENT_ACCUMULATION)}; received {accumulation}"
        )
    for key, low, high in (
        ("lora_rank", 1, 256), ("lora_alpha", 1, 512), ("max_seq_length", 64, 32768),
        ("seed", 0, 2**32 - 1),
    ):
        value = values.get(key)
        if type(value) is not int or not low <= value <= high:
            raise TrainingParameterError(f"EXECUTION_CONFIG_INVALID: {key} must be an integer in [{low}, {high}]")
    rate = values.get("learning_rate")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 1e-7 <= rate <= 1e-2 or not math.isfinite(rate):
        raise TrainingParameterError("EXECUTION_CONFIG_INVALID: learning_rate must be finite within [1e-7, 1e-2]")
    targets = values.get("target_modules")
    if not isinstance(targets, list) or not targets or not all(isinstance(item, str) and item in V2_TARGET_MODULES for item in targets):
        raise TrainingParameterError("EXECUTION_CONFIG_INVALID: unsupported target_modules")
    if values.get("quantization") != "nf4" or values.get("compute_dtype") not in {"bfloat16", "float16", "float32"}:
        raise TrainingParameterError("EXECUTION_CONFIG_UNSUPPORTED: quantization/compute_dtype")
    if values.get("training_method", "qlora") != "qlora":
        raise TrainingParameterError("EXECUTION_CONFIG_UNSUPPORTED: v2 implements NF4 QLoRA only")
    if values.get("artifact_policy") != "final_adapter":
        raise TrainingParameterError("EXECUTION_CONFIG_UNSUPPORTED: v2 still emits a final adapter")
    if values.get("checkpoint_policy") not in V2_ALLOWED_CHECKPOINT_POLICIES:
        raise TrainingParameterError(
            "EXECUTION_CONFIG_UNSUPPORTED: v2 checkpoint_policy must be one of "
            f"{sorted(V2_ALLOWED_CHECKPOINT_POLICIES)}"
        )
    resolve_epochs_and_cap(values)


def execution_document_v2(job_id: object, payload: Mapping[str, object], mode: str, worker_id: str | None) -> dict:
    config = {name: payload[name] for name in V2_HP_KEYS if name in payload and not (name == "effective_batch_size" and payload[name] is None)}
    config.update(normalize_batch_parameters(payload))
    epochs, cap = resolve_epochs_and_cap(payload)
    config.setdefault("num_train_epochs", epochs)
    config.setdefault("max_steps_cap", cap)
    return {
        "schema_version": CONFIG_VERSION_V2, "job_id": str(job_id), "worker_id": worker_id,
        "training_mode": mode, "training_method": payload.get("training_method", payload.get("method")),
        "output_model_name": payload.get("output_model_name"),
        "base_model_id": payload.get("base_model_id", payload.get("base_model")),
        "base_model_revision": payload.get("base_model_revision"), "model_metadata": payload.get("model_metadata"),
        "dataset_id": payload.get("dataset_id"), "dataset_version": payload.get("dataset_version"),
        "dataset_sha256": payload.get("dataset_sha256"), "dataset_snapshot_id": payload.get("dataset_snapshot_id"),
        "dataset_metadata": payload.get("dataset_metadata"), "config": config,
        "execution_timeout_seconds": payload.get("execution_timeout_seconds"),
        "queue_ttl_seconds": payload.get("queue_ttl_seconds"),
        "resource_requirements": payload.get("resource_requirements", {}),
    }


def config_digest_v2(document: Mapping[str, object]) -> str:
    try:
        encoded = json.dumps(dict(document), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise TrainingParameterError("EXECUTION_CONFIG_INVALID: configuration is not canonical JSON") from error
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_v2_claim_config(claim: Mapping[str, object]) -> dict:
    from packages.schemas.training_execution import ResourceLimits, ResourceRequirements

    document = claim.get("execution_config")
    if not isinstance(document, dict) or document.get("schema_version") != CONFIG_VERSION_V2:
        raise TrainingParameterError("EXECUTION_CONFIG_REQUIRED: approved v2 configuration identity is missing")
    validate_v2_execution_parameters({**claim["config"], "training_method": claim["training_method"]})
    if claim.get("config_sha256") != config_digest_v2(document):
        raise TrainingParameterError("EXECUTION_CONFIG_MISMATCH: approved v2 digest differs")
    for name in (
        "job_id", "worker_id", "training_mode", "training_method", "output_model_name",
        "base_model_id", "base_model_revision", "model_metadata", "dataset_id", "dataset_version",
        "dataset_sha256", "dataset_metadata", "dataset_snapshot_id",
    ):
        actual = claim.get(name)
        if name in {"job_id", "dataset_snapshot_id"} and actual is not None:
            actual = str(actual)
        expected = document.get(name)
        if name == "dataset_metadata" and isinstance(expected, dict) and isinstance(actual, dict):
            expected = {"multi_turn": False, **expected}
            actual = {"multi_turn": False, **actual}
        if expected != actual:
            raise TrainingParameterError(f"EXECUTION_CONFIG_MISMATCH: {name}")
    if document.get("config") != claim.get("config"):
        raise TrainingParameterError("EXECUTION_CONFIG_MISMATCH: Claim parameters changed")
    for key in ("execution_timeout_seconds", "queue_ttl_seconds"):
        value = document.get(key)
        if type(value) is not int or value < 1:
            raise TrainingParameterError(f"EXECUTION_CONFIG_INVALID: {key} must be a positive integer")
    ResourceRequirements.model_validate(document.get("resource_requirements"))
    limits = ResourceLimits.model_validate(claim.get("resource_limits"))
    if limits.runtime_seconds > document["execution_timeout_seconds"]:
        raise TrainingParameterError("RESOURCE_LIMIT_INVALID: Core runtime cannot exceed task deadline")
    return document


def is_v2_claim(claim: Mapping[str, object]) -> bool:
    document = claim.get("execution_config")
    return isinstance(document, dict) and document.get("schema_version") == CONFIG_VERSION_V2


def effective_resource_limits_v2(claim: Mapping[str, object], runtime: int, output_bytes: int):
    """v2 mirror of :func:`training_execution.effective_resource_limits`.

    Re-validates the approved v2 execution document (defense-in-depth) and then
    clamps the Core resource limits against the worker-side ceilings. Returns the
    same ``ResourceLimits`` model so callers share the v1 accessor shape.
    """
    from packages.schemas.training_execution import ResourceLimits

    validate_v2_claim_config(claim)
    core = ResourceLimits.model_validate(claim["resource_limits"])
    return ResourceLimits(
        runtime_seconds=min(core.runtime_seconds, runtime),
        adapter_max_size_bytes=min(core.adapter_max_size_bytes, output_bytes),
    )
