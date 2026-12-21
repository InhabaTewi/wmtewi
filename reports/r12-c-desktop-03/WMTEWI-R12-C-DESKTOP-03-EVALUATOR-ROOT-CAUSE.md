# Evaluator Root Cause

## Finding: original D02 cause unconfirmed

The original Desktop 02 post-action evaluator failure cannot be diagnosed from its retained trace: the underlying error code was absent, and the failure was not reproduced during this phase. The provider diagnostics added in this phase preserve only safe metadata: HTTP status, diagnostic code, request/response hashes, prompt/completion tokens, `finish_reason`, and truncation state. Raw model responses are not persisted.

## Real observations

- Task `2d13e0bd-f253-4f9f-bcb6-ae435eb05145` completed a four-action local-Qwen task. Its final evaluator returned `complete`; captured calls had `finish_reason=stop` and `truncated=false`.
- Corrected task `9d0e7250-8e1b-4569-b524-a065536490b5` executed two corrected actions, both UIA-verified. Its final model call returned a valid `blocked` status (1,337 prompt tokens, 67 completion tokens, 1,303 ms, `finish_reason=stop`, not truncated). The task therefore ended `model_blocked`, although the synthetic form state matched the corrected field goals.

The latter trace rules out a transport failure, invalid structured JSON, and output truncation for that particular failure. It does not establish why the model selected `blocked`; raw response text was intentionally not retained. This is a separate observed failure, not proof of the original D02 cause.

## Result

`EVALUATOR_ROOT_CAUSE_CONFIRMED=PARTIAL` and `EVALUATOR_RECOVERY=PARTIAL`. Evaluator validation remains enabled. No blocked result was converted to success, and no completion check was bypassed.
