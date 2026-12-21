# WMTEWI R12-C Desktop 01 Agent Loop

## State and execution sequence

The service implements:

1. Validate the selected window and collect a fresh UIA observation.
2. Request a bounded structured plan.
3. Enforce the step budget and task timeout.
4. Classify each action through the independent policy layer.
5. In collaborative mode, wait for approval of the exact pending action.
6. Re-observe and revalidate the target before dispatch.
7. Execute only an allowed structured UI action.
8. Re-observe the window and verify the resulting state.
9. Record the outcome and stop, complete, or perform one constrained recovery replan.

Each task has a user-selected window, a maximum step count, a timeout and an explicit authorization state. A failed or uncertain action is not silently reported as successful.

## Operator control

- Pause prevents pending approval from dispatching until resumed.
- Takeover stops further agent input. Returning control requires explicit reauthorization and a fresh observation/plan.
- Stop and emergency stop wake pending waits and end the task.
- Submit/high-impact actions require their own confirmation; policy-denied actions remain denied regardless of the planner.

## Evidence and limits

The local fixture plan completed a real three-action form workflow (type, select, submit), with user approval per action, and verified the submitted state. Browser E2E also exercised pause/resume, manual local input during takeover, reauthorization/replanning, observe-only guidance and emergency stop.

The fixture planner is intentionally deterministic and supports only the synthetic test objective. No real Qwen call, arbitrary natural-language planning, autonomous-mode task, or model-driven recovery was verified. The implementation therefore demonstrates the bounded loop and real executor, not a broadly capable autonomous agent.
