"""Shared, explicit task parameters; no Trainer standalone defaults."""

from typing import Annotated

from pydantic import BeforeValidator


class TrainingParameterError(ValueError):
    pass


def validate_lora_dropout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TrainingParameterError("lora_dropout must be a number, without string/bool coercion")
    if not 0 <= value <= 1:
        raise TrainingParameterError("lora_dropout must be finite and within [0, 1]")
    return float(value)


LoraDropout = Annotated[float, BeforeValidator(validate_lora_dropout)]


def require_lora_dropout(parameters: dict) -> float:
    if "lora_dropout" not in parameters:
        raise TrainingParameterError("lora_dropout is required before training admission; no default is applied")
    return validate_lora_dropout(parameters["lora_dropout"])
