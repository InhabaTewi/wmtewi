# WMTEWI R12-C Desktop 01 Integration Report

## Scope and safety

Implemented on `feature/wmtewi-r12c-desktop-agent`, based on the verified AB-02 source head `c90384bad1bcf7c9d01e22fa1aa41455d8b29c29`. Work was confined to the independent Windows worktree and a loopback-only browser/API harness with a dedicated synthetic WinForms target. No active C20 Core, production service, Worker identity, real QQ conversation, model training, or production Persona was changed or invoked.

The test planner was explicitly `deterministic-test-fixture-not-a-model`. The Qwen credential file failed the existing private-file ACL requirement; its contents were not read or used. Real model planning and the seven-case candidate regression therefore remain blocked.

## Acceptance status

| Check | Status | Evidence |
|---|---|---|
| FOUR_CANDIDATES_7_OF_7 | BLOCKED | The AB-02 trace set previously passed 4/7; no new real-Qwen run was made. |
| INDEPENDENT_COMPLETENESS | BLOCKED | The independent real-model test set could not be run without a safe Qwen credential. |
| CANDIDATE_DIVERSITY | PARTIAL | One structured four-strategy response is enforced; the existing lexical near-duplicate check is not semantic proof. |
| TRACE_PRESERVED | PASS | Candidate-set response and request/response hashes are attached to the shared generation trace and covered by tests. |
| DESKTOP_OBSERVATION | PASS | Real local UIA observation, window metadata, screenshot preview, bounds and DPI were exercised. |
| UI_AUTOMATION_DISCOVERY | PASS | The isolated WinForms controls were enumerated and targeted by automation ID. |
| WINDOW_COORDINATE_MAPPING | PASS | Bounds/DPI-bound coordinate checks and stale-coordinate rejection were tested. |
| REAL_MOUSE_CONTROL | PASS | A real local click was executed and verified against the isolated form. |
| REAL_KEYBOARD_CONTROL | PASS | Unicode text entry and ComboBox selection were executed and read back. |
| OBSERVE_MODE_ACTION_DENIED | PASS | Observe mode returned `guidance_ready`; no input action or input trace was produced. |
| USER_PAUSE_AND_TAKEOVER | PASS | Browser pause/resume, manual local input during takeover, then explicit reauthorization and fresh approval were verified. |
| EMERGENCY_STOP | PASS | Browser emergency-stop ended a pending task with zero input actions. |
| AUTHORIZATION_ENFORCED | PASS | Input and submit actions required the configured authorization/individual confirmation gates; unit tests cover denied policy paths. |
| FORM_TASK_E2E | PASS | The isolated form was filled, a choice selected, submit individually confirmed, and the resulting state verified. |
| STATE_CHANGE_RECOVERY | PARTIAL | Stale geometry and missing-target handling are covered, but deliberate window relocation/DPI-change recovery was not fully exercised. |
| AGENT_LOOP_REAL_EXECUTION | PASS | The bounded deterministic fixture plan traversed observe, authorize, execute, verify, and completion against real Windows controls. |
| MODEL_PLANNING_REAL_CALL | BLOCKED | No real Qwen planner call was made; the local credential ACL did not pass the private-file check. |
| DESKTOP_FRONTEND_E2E | PASS | Real Chromium exercised the local API, approvals, pause/takeover, completion, observe mode and emergency stop. |
| TRACE_AND_HISTORY | PASS | Refresh restored the completed task while the local API process remained available; JSONL audit entries contain metadata/hashes, not typed values. |
| GITHUB_PUSH_VERIFIED | BLOCKED | The GitHub branch is not published; HTTPS egress to port 443 failed and the existing SSH identity was rejected by GitHub. |
| ACTIVE_C20_UNCHANGED | PASS | No connection, deployment, migration, or database operation against active C20 was performed. |
| PRODUCTION_UNCHANGED | PASS | All execution stayed in the local development worktree and isolated test harness. |
| REAL_QQ_NOT_SENT | PASS | No QQ action or outbound message was invoked. |
| TRAINING_NOT_STARTED | PASS | No training or QLoRA task was launched. |

## Build and test evidence

- Python full suite: 209 passed; one third-party Starlette/httpx deprecation warning.
- Web: TypeScript check passed; 35 tests passed; production build passed.
- Real browser: desktop and 390 CSS-pixel viewport workflows completed in Chromium. `innerWidth` was 390 px, document `scrollWidth` was 375 px due to the vertical scrollbar, and no element overflowed the available document width.
- Real Windows target: UIA discovery, local screenshot, typing, selection, click, submit verification, pause/takeover and emergency stop were exercised against the dedicated synthetic form.

## Remaining gaps

1. Establish a properly ACL-protected local model credential through the normal owner-approved process; then rerun the seven AB-02 cases and the independent completeness set with real Qwen.
2. Measure semantic candidate diversity, not only structured strategy labels and lexical similarity.
3. Validate real Qwen planning and confirm the deployed model/input endpoint's image capabilities. This implementation supplies structured UIA data, not screenshot pixels, to the planner.
4. Exercise deliberate window movement/DPI changes and injected focus/element-loss recovery in a fresh test session.
5. Test autonomous mode on a bounded synthetic task; this run directly exercised collaborative and observe modes.
6. This is source-only development; it is not deployed to C20 or production.

See the architecture, Windows control, agent-loop, safety, browser, candidate-fix, GitHub-sync, verification and rollback documents alongside this report.
