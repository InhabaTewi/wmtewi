"""Measured training values and authenticated Worker completion evidence."""

import math
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field

from packages.schemas.training_steps import MAX_TRAINING_STEPS
from packages.schemas.training_model import TrainingModelMetadata
from packages.schemas.training_dataset import TrainingDatasetMetadata
from packages.schemas.training_adapter import AdapterManifest
from packages.schemas.training_execution import ExecutionReceipt


def finite_nonnegative(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("metric must be a finite number, without string/bool coercion")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError("metric exceeds finite numeric range") from error
    if not math.isfinite(number) or number < 0:
        raise ValueError("metric must be finite and nonnegative")
    return number


MetricValue = Annotated[float, BeforeValidator(finite_nonnegative)]
ResultReference = Annotated[str, Field(strict=True, min_length=1, max_length=1024)]
TrainingStage = Literal[
    "resource_gate", "model_load", "adapter_setup", "dataset_load", "training",
    "adapter_save", "adapter_reload", "result_validation", "finished",
]
TRAINING_STAGE_ORDER = {
    name: index for index, name in enumerate((
        "resource_gate", "model_load", "adapter_setup", "dataset_load", "training",
        "adapter_save", "adapter_reload", "result_validation", "finished",
    ))
}


class TrainingExecutionEvidence(BaseModel):
    source: Literal["validated-worker-output-v1", "validated-worker-output-v2"]
    exit_code: int = Field(strict=True)
    completed_steps: int = Field(strict=True, ge=1, le=MAX_TRAINING_STEPS)
    final_loss: MetricValue
    metrics_ref: ResultReference
    report_ref: ResultReference
    manifest_ref: ResultReference
    adapter_artifact_id: ResultReference | None = None
    stdout_ref: ResultReference | None = None
    stderr_ref: ResultReference | None = None
    model_verification: TrainingModelMetadata | None = None
    dataset_verification: TrainingDatasetMetadata | None = None
    adapter_manifest: AdapterManifest | None = None
    execution_receipt: ExecutionReceipt | None = None


def validate_final_metrics(metrics: dict, evidence: TrainingExecutionEvidence) -> None:
    if "step" in metrics and (type(metrics["step"]) is not int or metrics["step"] != evidence.completed_steps):
        raise ValueError("final metric step differs from completed steps")
    if "loss" in metrics and finite_nonnegative(metrics["loss"]) != evidence.final_loss:
        raise ValueError("final metric loss differs from completion evidence")
    for field in ("learning_rate", "peak_vram_mib", "peak_vram_reserved_mib", "elapsed_seconds"):
        if metrics.get(field) is not None:
            finite_nonnegative(metrics[field])
    if "steps" in metrics:
        records = metrics["steps"]
        if not isinstance(records, list) or len(records) != evidence.completed_steps:
            raise ValueError("final step records do not match completed steps")
        for index, record in enumerate(records):
            if not isinstance(record, dict) or type(record.get("step")) is not int or record["step"] != index:
                raise ValueError("final step records must be contiguous")
            finite_nonnegative(record.get("loss"))
            finite_nonnegative(record.get("step_seconds"))
            if type(record.get("num_params_with_grad")) is not int or record["num_params_with_grad"] <= 0 or record.get("grad_nonfinite") != []:
                raise ValueError("final gradient evidence is invalid")
        if finite_nonnegative(records[-1]["loss"]) != evidence.final_loss:
            raise ValueError("final step loss differs from final evidence")
