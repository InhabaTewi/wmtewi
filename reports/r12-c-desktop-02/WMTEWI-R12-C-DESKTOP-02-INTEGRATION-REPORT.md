# WMTEWI R12-C Desktop 02 — Integration Report

## Result

**Overall: PARTIAL.** The real local Qwen planner, UIA-only observation, bounded action schema, human approval, user correction, pause/resume, takeover, and emergency stop were exercised against the isolated WinForms test window. The full browser collaborative task did not finish: after two verified field actions, the model evaluation failed and the agent stopped safely. The exact provider error was not retained by that run; a focused code change now records the stable planner error code on subsequent failures.

## Environment and safety

- Worktree: `D:\AIGC\wmtewi-r12c-desktop-dev`
- Branch: `feature/wmtewi-r12c-desktop-agent`
- Local model: `r12c09-qwen35-9b`, loopback endpoint `127.0.0.1:25109`
- Browser/API E2E used loopback-only ports 5174/8765 and the synthetic dynamic WinForms form (PID 6556 during the run).
- No C20 Core, production service, QQ, Worker identity, or training job was operated. No screenshot or credential was sent to an external provider.
- The model API key remains in its existing ACL-protected local file; it was not printed, changed, or uploaded.

## Acceptance

| Metric | Result | Evidence / qualification |
|---|---|---|
| MODEL_CREDENTIAL_SECURE | PASS | Existing Desktop 01 ACL verification passed; this run did not read or alter file contents/ACL. |
| REAL_QWEN_PLANNING | PASS | Real loopback Qwen produced UIA-targeted plans and post-action re-plans. |
| MODEL_ACTION_SCHEMA_VALIDATION | PASS | Strict action schema/UIA target checks; `tests/test_windows_desktop_agent.py` passes. |
| REAL_WINDOWS_AGENT_LOOP | PARTIAL | Real actions and verification occurred; browser task then stopped on model evaluation failure. |
| NATURAL_LANGUAGE_TASK_E2E | PASS | Prior isolated form run completed field entry and separately confirmed submit using real Qwen. |
| DYNAMIC_UI_REPLANNING | PASS | Dynamic form layout changed; after selecting Medium, Qwen replanned Notes from the fresh UIA state. |
| WINDOW_MOVEMENT_RECOVERY | PASS | Prior real window-move/UIA check passed; no stale-coordinate model actions are allowed. |
| DPI_CHANGE_RECOVERY | NOT_TESTED | A DPI change was not safely switched; observed test window DPI was 96. |
| FAILURE_RECOVERY | PARTIAL | Agent safely failed after model evaluation error; automatic recovery from that provider failure was not demonstrated. |
| USER_CORRECTION | PASS | Browser correction replaced the old High/Original plan with Medium/Corrected and required renewed authorization. |
| AUTONOMOUS_SYNTHETIC_TASK | PASS | Prior real Qwen run completed synthetic field entry and stopped for separate submit approval. |
| COLLABORATIVE_MODE | PASS | Browser required per-action approval; two synthetic field actions were individually confirmed and verified. |
| OBSERVE_MODE_ACTION_DENIED | PASS | Model returned three suggestions; Observe remained `guidance_ready` with zero action traces. |
| MODEL_OBSERVATION_GUIDANCE | PASS | Real Qwen summarized visible form controls and proposed UIA-targeted guidance. |
| IMAGE_INPUT_CAPABILITY_VERIFIED | PASS | Controlled loopback image probe returned HTTP 500 classified as image input unsupported; model remains UIA/text-only. |
| FOUR_CANDIDATES_7_OF_7 | PARTIAL | The seven prompt texts passed 7/7 with reconstructed minimal context, not the original 21-message snapshots. |
| FOUR_CANDIDATES_INDEPENDENT_SET | PASS | 10/10 additional synthetic cases returned four schema-valid candidates passing the repository distinctness validator. |
| SEMANTIC_CANDIDATE_DIVERSITY | PARTIAL | String-similarity validator passed; human semantic/persona review found follow-up/service-tone weaknesses. |
| REAL_CHROMIUM_E2E | PARTIAL | Real Chromium, local API and Qwen were used; the collaborative session safely failed after two verified actions. |
| GITHUB_PUSH_VERIFIED | BLOCKED | No GitHub write authorization; no push or PR was attempted in this phase. |
| ACTIVE_C20_UNCHANGED | PASS | No connection or write to C20 was made. |
| PRODUCTION_UNCHANGED | PASS | All test operations were local and synthetic. |
| REAL_QQ_NOT_SENT | PASS | No QQ action was performed. |
| TRAINING_NOT_STARTED | PASS | No training was started. |

## Code and evidence

- Planner failure handling now stores the safe `PlannerUnavailable.code` in task status and an audit event; a regression test verifies it.
- Corrected the synthetic form reset so its accessible status label is reset along with the visible status.
- Raw synthetic candidate results and per-call hashes/timings are in [`candidate-runs.json`](./candidate-runs.json).
- The local Desktop Agent audit traces remain under `%LOCALAPPDATA%\WMTEWI\DesktopAgent\traces\`; they contain metadata/hashes, not entered field values.
- Python verification: `tests/test_windows_desktop_agent.py` — 21 passed. Prior Desktop 01 Web tests, typecheck, and build had passed; no Web source was changed in this run.

## Remaining gaps

1. Re-run the exact seven AB-02 cases with their original full context snapshots; the archived matrix confirms the prior 4/7 baseline.
2. Resolve and re-test the real Qwen post-action evaluation failure using the newly recorded safe provider error code.
3. Perform safe DPI-change recovery testing; maintain UIA-only perception unless a future authorized multimodal deployment is verified.
4. Human-review candidate semantics and persona quality; structural distinctness alone is insufficient.
5. Obtain authorized GitHub write access before pushing this branch.
