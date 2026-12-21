# WMTEWI R12-C Desktop 02 — Real Planning

## Model and boundary

- Model alias: `r12c09-qwen35-9b`.
- Endpoint: loopback `http://127.0.0.1:25109/v1`; the planner rejects non-loopback URLs.
- The planner receives the natural-language goal, mode, authorized window identity, UIA tree, window bounds/DPI, progress and remaining-step budget, recent action outcomes, correction, and recovery history.
- It returns a strict structured plan. Model actions are restricted to allowlisted UI actions and visible/enabled UIA targets; coordinates and shell/system commands are not accepted.
- The existing protected model key was used locally and never emitted to logs or source.

## Real Qwen evidence

1. **Autonomous synthetic form run (prior Desktop 02 execution):** Qwen planned Project name, Priority, Notes, and a final Submit action. The first three were executed and verified; Submit waited for separate user approval. The task then completed. The run recorded five model calls.
2. **Observe-mode Chromium run:** Qwen identified the Project name, Priority, and Notes controls and proposed three actions. The task ended as `guidance_ready`; action log count remained zero.
3. **Collaborative correction run:** Qwen first planned Project name, High, and Original. Before any action, the user changed the goal to Medium and Corrected. Qwen re-observed and produced a revised plan. After explicit user approval, selecting Medium and entering Corrected each succeeded and verified in UIA.
4. **Takeover run:** Qwen planned a single Project name action. User takeover stopped the pending action; explicit reauthorization triggered a new Qwen plan. Emergency stop then stopped the task before any action.

The browser correction session later stopped with `model_evaluation_failed` during post-action evaluation. The original handler discarded the underlying stable error code, so that run cannot be diagnosed more narrowly from its trace. The code now records that code and a `model_evaluation_failed` audit event on future failures; the focused regression test passes.

## Limitation

These are real local Qwen calls, but not Core inference-job or Worker-queue calls. The planner consumes UIA text/structure only. It does not interpret screenshots. The full Windows loop is **PARTIAL** until post-action evaluation is repeatably successful and the actual failure code is captured.
