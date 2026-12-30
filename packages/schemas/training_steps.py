"""Step budgets shared by Core, Worker and the FIXED canary trainer bridge."""

from collections.abc import Mapping

MAX_TRAINING_STEPS = 1_000_000
FIXED_TRAINER_MAX_STEPS = 3


class TrainingStepError(ValueError):
    pass


def validate_step_count(value: object, *, limit: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TrainingStepError("max_steps must be an integer (no coercion or fallback)")
    if not 1 <= value <= limit:
        raise TrainingStepError(f"max_steps {value} must be within [1, {limit}]")
    return value


def effective_step_limit(*limits: int) -> int:
    for limit in limits:
        validate_step_count(limit, limit=MAX_TRAINING_STEPS)
    return min(limits)


def requested_steps(config: Mapping[str, object], *, limit: int) -> int:
    values = [config[key] for key in ("max_steps", "num_train_steps") if key in config]
    if not values:
        raise TrainingStepError("max_steps is required")
    steps = validate_step_count(values[0], limit=limit)
    for value in values[1:]:
        if validate_step_count(value, limit=limit) != steps:
            raise TrainingStepError("max_steps and num_train_steps disagree; refusing silent override")
    return steps
