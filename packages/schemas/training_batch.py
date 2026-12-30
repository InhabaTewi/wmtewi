"""Declared batch parameters and the immutable FIXED executor's actual capability."""

from collections.abc import Mapping
from dataclasses import dataclass

from packages.schemas.training_parameters import TrainingParameterError

FIXED_MICRO_BATCH_SIZE = 1
FIXED_GRADIENT_ACCUMULATION = 1
FIXED_DATA_PARALLEL_REPLICAS = 1
BATCH_ALIASES = {
    "micro_batch_size": ("micro_batch_size", "per_device_train_batch_size", "batch_size"),
    "gradient_accumulation": ("gradient_accumulation", "gradient_accumulation_steps"),
}


def positive_batch_integer(value: object, name: str) -> int:
    if type(value) is not int or value < 1:
        raise TrainingParameterError(f"BATCH_PARAMETER_INVALID: {name} must be a positive integer without coercion")
    return value


def normalize_batch_parameters(parameters: Mapping[str, object], *, required: bool = True) -> dict[str, int]:
    resolved = {}
    for canonical, aliases in BATCH_ALIASES.items():
        supplied = [
            (alias, positive_batch_integer(parameters[alias], alias))
            for alias in aliases if alias in parameters
        ]
        if not supplied:
            if required:
                raise TrainingParameterError(f"BATCH_PARAMETER_REQUIRED: {canonical}; no default is applied")
            continue
        if any(value != supplied[0][1] for _, value in supplied):
            raise TrainingParameterError(f"BATCH_PARAMETER_CONFLICT: {canonical} aliases disagree")
        resolved[canonical] = supplied[0][1]
    if parameters.get("effective_batch_size") is not None:
        declared = positive_batch_integer(parameters["effective_batch_size"], "effective_batch_size")
        if all(name in resolved for name in BATCH_ALIASES):
            expected = resolved["micro_batch_size"] * resolved["gradient_accumulation"] * FIXED_DATA_PARALLEL_REPLICAS
            if declared != expected:
                raise TrainingParameterError(f"EFFECTIVE_BATCH_MISMATCH: declared {declared} != single-replica {expected}")
        resolved["effective_batch_size"] = declared
    for name in ("data_parallel_device_count", "world_size"):
        if name in parameters:
            raise TrainingParameterError(f"BATCH_CAPABILITY_UNSUPPORTED: {name} is not a supported distributed-training parameter")
    return resolved


@dataclass(frozen=True)
class FixedBatch:
    micro_batch_size: int
    gradient_accumulation: int

    @property
    def effective_batch_size(self) -> int:
        return self.micro_batch_size * self.gradient_accumulation * FIXED_DATA_PARALLEL_REPLICAS


def require_fixed_batch(parameters: Mapping[str, object]) -> FixedBatch:
    resolved = normalize_batch_parameters(parameters)
    micro, accumulation = resolved["micro_batch_size"], resolved["gradient_accumulation"]
    if (micro, accumulation) != (FIXED_MICRO_BATCH_SIZE, FIXED_GRADIENT_ACCUMULATION):
        raise TrainingParameterError(
            "BATCH_CAPABILITY_UNSUPPORTED: FIXED executes one sample per optimizer update, "
            f"requires micro_batch_size=1 and gradient_accumulation=1; received {micro}, {accumulation}"
        )
    return FixedBatch(micro, accumulation)
