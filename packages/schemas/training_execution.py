"""C10 immutable task configuration and enforceable resource envelopes."""

import hashlib
import json
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.training_batch import normalize_batch_parameters, require_fixed_batch
from packages.schemas.training_parameters import TrainingParameterError, require_lora_dropout

CONFIG_VERSION = "wmtewi-training-execution-v1"
HP_KEYS = (
    "lora_rank", "lora_alpha", "lora_dropout", "target_modules", "learning_rate",
    "max_seq_length", "micro_batch_size", "gradient_accumulation", "effective_batch_size",
    "max_steps", "seed", "quantization", "compute_dtype", "checkpoint_policy", "artifact_policy",
)
TARGET_MODULES = frozenset({
    "q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj",
    "in_proj_qkv", "in_proj_z", "out_proj",
})


class ResourceRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_free_vram_mb: int | None = Field(default=None, strict=True, ge=0)
    max_gpu_util_percent: int | None = Field(default=None, strict=True, ge=0, le=100)
    min_output_free_bytes: int | None = Field(default=None, strict=True, ge=1)


class ResourceLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runtime_seconds: int = Field(strict=True, ge=1)
    adapter_max_size_bytes: int = Field(strict=True, ge=1)


class ExecutionReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["wmtewi-training-execution-v1", "wmtewi-training-execution-v2"]
    config_sha256: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")
    execution_config: dict
    effective_limits: ResourceLimits
    raw_training_config_sha256: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")
    trainer_metadata_differences: dict


def validate_execution_parameters(values: dict) -> None:
    require_lora_dropout(values)
    require_fixed_batch(values)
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
    if not isinstance(targets, list) or not targets or not all(isinstance(item, str) and item in TARGET_MODULES for item in targets):
        raise TrainingParameterError("EXECUTION_CONFIG_INVALID: unsupported target_modules")
    if values.get("quantization") != "nf4" or values.get("compute_dtype") not in {"bfloat16", "float16", "float32"}:
        raise TrainingParameterError("EXECUTION_CONFIG_UNSUPPORTED: quantization/compute_dtype")
    if values.get("training_method", "qlora") != "qlora":
        raise TrainingParameterError("EXECUTION_CONFIG_UNSUPPORTED: FIXED implements NF4 QLoRA only")
    # FIXED only saves a final adapter, not intermediate checkpoints.
    if values.get("checkpoint_policy") != "final" or values.get("artifact_policy") != "final_adapter":
        raise TrainingParameterError("EXECUTION_CONFIG_UNSUPPORTED: FIXED requires final/final_adapter policies")


def execution_document(job_id: object, payload: dict, mode: str, worker_id: str | None) -> dict:
    config = {name: payload[name] for name in HP_KEYS if name in payload and not (name == "effective_batch_size" and payload[name] is None)}
    config.update(normalize_batch_parameters(payload))
    return {
        "schema_version": CONFIG_VERSION, "job_id": str(job_id), "worker_id": worker_id,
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


def config_digest(document: dict) -> str:
    try:
        encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise TrainingParameterError("EXECUTION_CONFIG_INVALID: configuration is not canonical JSON") from error
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_claim_config(claim: dict) -> dict:
    document = claim.get("execution_config")
    if not isinstance(document, dict) or document.get("schema_version") != CONFIG_VERSION:
        raise TrainingParameterError("EXECUTION_CONFIG_REQUIRED: approved configuration identity is missing")
    validate_execution_parameters({**claim["config"], "training_method": claim["training_method"]})
    if claim.get("config_sha256") != config_digest(document):
        raise TrainingParameterError("EXECUTION_CONFIG_MISMATCH: approved digest differs")
    for name in (
        "job_id", "worker_id", "training_mode", "training_method", "output_model_name",
        "base_model_id", "base_model_revision", "model_metadata", "dataset_id", "dataset_version",
        "dataset_sha256", "dataset_metadata", "dataset_snapshot_id",
    ):
        actual = claim.get(name)
        if name in {"job_id", "dataset_snapshot_id"} and actual is not None:
            actual = str(actual)
        if document.get(name) != actual:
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


def effective_resource_limits(claim: dict, runtime: int, output_bytes: int) -> ResourceLimits:
    validate_claim_config(claim)
    core = ResourceLimits.model_validate(claim["resource_limits"])
    return ResourceLimits(
        runtime_seconds=min(core.runtime_seconds, runtime),
        adapter_max_size_bytes=min(core.adapter_max_size_bytes, output_bytes),
    )
