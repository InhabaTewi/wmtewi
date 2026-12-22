# Evaluator Root Cause

## Finding: original D02 cause unconfirmed

The original Desktop 02 post-action evaluator failure cannot be diagnosed from its retained trace: the underlying error code was absent, and the failure was not reproduced during this phase. General audit traces preserve only safe metadata: HTTP status, diagnostic code, request/response hashes, prompt/completion tokens, `finish_reason`, and truncation state. Later controlled synthetic tests additionally captured raw model calls in an owner-only evidence directory, not in general audit logs or Git.

## Real observations

- Task `2d13e0bd-f253-4f9f-bcb6-ae435eb05145` completed a four-action local-Qwen task. Its final evaluator returned `complete`; captured calls had `finish_reason=stop` and `truncated=false`.
- Corrected task `9d0e7250-8e1b-4569-b524-a065536490b5` executed two corrected actions, both UIA-verified. Its final model call returned a valid `blocked` status (1,337 prompt tokens, 67 completion tokens, 1,303 ms, `finish_reason=stop`, not truncated). The task therefore ended `model_blocked`, although the synthetic form state matched the corrected field goals.
- Movement task `bdea76aa-bc8c-4bac-9443-b8a10bc4c6e7` entered the correct synthetic value but failed evaluation with `local_qwen_invalid_structured_schema`: HTTP 200, 1,294 prompt tokens, 89 completion tokens, `finish_reason=stop`, not truncated. This later failure is specifically a schema-validation failure; its raw response was not captured, so the invalid field and the original D02 cause remain unknown.
- Subsequent owner-only traced movement tests independently recorded one valid `blocked` response after a correct action, followed by a separate successful `complete` response after another correct action. Failed cases were retained, not converted to successes.
- A delayed-control test also exposed an initial-planning API error that hid a safe planner failure code behind `desktop_task_start_failed`. A focused regression reproduced that masking; the API now returns the safe `PlannerUnavailable.code` at HTTP 503. A second real delayed-control test returned `local_qwen_text_target_not_editable` and dispatched no input.

The corrected task `9d0e7250-8e1b-4569-b524-a065536490b5` rules out a transport failure, invalid structured JSON, and output truncation for that particular failure. It does not establish why the model selected `blocked`; that task's raw response was not retained. This is a separate observed failure, not proof of the original D02 cause.

## Result

`EVALUATOR_ROOT_CAUSE_CONFIRMED=PARTIAL` and `EVALUATOR_RECOVERY=PARTIAL`. Evaluator validation remains enabled. No blocked result was converted to success, and no completion check was bypassed.
