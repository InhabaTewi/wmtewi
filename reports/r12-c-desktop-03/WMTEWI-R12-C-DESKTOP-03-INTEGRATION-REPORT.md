# WMTEWI R12-C Desktop 03 — Integration Report

## Final acceptance: COMPLETE (core loop); remaining gaps PARTIAL

The Desktop 03 phase is complete for the requested isolated, approval-gated core-loop milestone. This is not a production-readiness or unrestricted autonomous-control acceptance. The evidence below is from the prior execution; final acceptance did not rerun tests.

Branch: `feature/wmtewi-r12c-desktop-agent`

Starting HEAD: `185c2829792e63241d10b119a6f3c4ef612d9c5d`

AB-02 base: `c90384bad1bcf7c9d01e22fa1aa41455d8b29c29`

### Completed

- Added safe provider diagnostics for status/error codes, token counts, finish reason, truncation, and response hashes. Raw model responses and field values are not written to audit traces.
- Re-observes the authorized window after approval. A changed state fingerprint or target name invalidates the approval, records an audit event, and requires a fresh model plan and approval. A focused regression test verifies that the old action is not dispatched.
- Verified a real local-Qwen/Chromium/WinForms four-action task. UI Automation verified each field action and the final submit; the real form state matched the synthetic goal.
- Verified Qwen guidance in Observe mode: the model proposed a field action, the session ended `guidance_ready`, the action log remained empty, and the synthetic form stayed unchanged.
- Verified a real corrected-goal task to completion: the old pending choice was cancelled, renewed authorization was required, both resulting actions were verified, and the final synthetic form values matched. Earlier corrected attempts remained `blocked` and `state_changed_before_execution`, respectively; neither is omitted.
- Verified a real two-action autonomous synthetic task to completion and checked the actual form. A state change caused a bounded replan before the second action.
- Fixed races where pause, takeover, or emergency stop during pre-dispatch observation could permit subsequent input, and where a later evaluator response could overwrite stop/takeover status. Unit tests reproduce each race; a real browser run verified pause, takeover, reauthorization, and emergency stop without input.
- Moved the isolated test window while an action awaited approval. The new runtime recorded `action_invalidated_by_state_change`, invalidated the prior approval, and replanned. Qwen then proposed an empty text entry inconsistent with the goal; the action was rejected and no input was dispatched.
- Ran ten new independent synthetic candidate cases: ten produced four structured candidates and nine passed the existing distinctness validator. Semantic, instruction-following, and safety problems remain despite the 90% validator result.
- Recovered all seven exact AB-02 v3 frozen contexts from the retained synthetic evidence database by matching every candidate hash. A real-Qwen replay with the current one-call strategy returned four structured, string-distinct candidates in 7/7 cases; semantic review remains separate.
- A later real movement test replanned, obtained fresh approval, entered the requested value, and completed. Separate disabled-control, delayed-control and foreground-loss tests safely refused input or stopped; the latter two did not demonstrate same-task completion.
- Fixed an initial-planning API path that hid the diagnostic error code. A real delayed-control retest now reports the safe reason rather than the generic start failure.
- Full Python tests passed. Web tests passed (35); Web build passed. Web lint exited successfully with existing warnings.

### Remaining gaps

- The original D02 evaluator failure is not reproduced; its earlier trace did not retain an error code. A later real trace shows a valid Qwen `blocked` result after verified corrected actions, not a provider, JSON, or truncation failure.
- The new 7/7 original-context run changes the candidate-generation strategy and is not an identical-request replay. Exact original runtime sampling defaults were not independently established.
- Real DPI switching remains untested. Automatic same-task recovery after a hidden control reappears and completion after foreground loss remain unverified.
- The autonomous-mode policy does not technically confine unattended low-risk actions to an attested synthetic process, and there is no control-client disconnect heartbeat. New autonomous tasks are therefore disabled at the service boundary and the Web selector; the earlier autonomous success predates this safety gate. Collaborative mode still lacks client-disconnect detection for an already-approved action and must be supervised.
- Desktop 01/02/03 implementation commits were normally pushed and remote HEAD was verified. No PR was created; see the GitHub sync report.

No C20 Core, production, R12-B, real QQ, training, or external provider operation was performed. The browser development-login endpoint was stubbed only; the Web UI, Desktop Agent API, local Qwen, and Windows test form were real.

### Final acceptance matrix

| Item | Status | Evidence and limits |
|---|---|---|
| Original evaluator failure | PARTIAL | The original error code was lost and its cause remains unknown. A later untruncated response failed schema validation; safe error diagnostics and a separate initial-planner API error-code fix were verified. See [root-cause report](./WMTEWI-R12-C-DESKTOP-03-EVALUATOR-ROOT-CAUSE.md). |
| Real Qwen multi-step loop | PASS | Task `47e81112-32ac-48da-8336-1b85ced1a278`: four individually approved, UIA-verified actions; three `model_replanned` events and final `model_evaluation=complete` at four steps. Independent UIA checks verified final form state. See [real-agent evidence](./WMTEWI-R12-C-DESKTOP-03-REAL-AGENT-E2E.md). |
| Dynamic state and correction | PARTIAL | Real window movement recovered to completion and corrected-goal task `a4d47dbe-15b6-46f2-ad48-7eb0e4efd78b` completed. Hidden/disabled controls and focus loss safely stopped or refused input; same-task completion after reappearance or focus loss remains unverified. Real DPI change was not tested. See [recovery report](./WMTEWI-R12-C-DESKTOP-03-DYNAMIC-UI-RECOVERY.md). |
| Observe, pause, takeover, emergency stop | PASS | Live browser observations and task `504b8fed-9cbf-4452-a40b-5c869e742e0d` show zero dispatched actions, takeover authorization revocation and stop; Observe task `022b3d91-6f01-4686-9c5c-8ca1d34632ed` also dispatched none. The interruption trace records the empty action log; browser control-state observations are documented in the [real-agent report](./WMTEWI-R12-C-DESKTOP-03-REAL-AGENT-E2E.md). Autonomous task creation is now disabled; collaborative control still lacks a client-disconnect heartbeat. |
| AB-02 original-context regression | PASS | All seven exact 21-message frozen snapshots were recovered and replayed with real Qwen: 7/7 schema- and string-distinctness-valid. This used the current one-call strategy, not an identical replay of the original four calls. See [candidate evidence](./WMTEWI-R12-C-DESKTOP-03-CANDIDATE-REGRESSION.md). |
| Candidate semantic diversity | PARTIAL | Actual synthetic outputs were qualitatively reviewed and duplication, instruction-following and safety concerns were documented. The recovered original-context outputs have not received an independent human semantic/Persona review. See [candidate evidence](./WMTEWI-R12-C-DESKTOP-03-CANDIDATE-REGRESSION.md). |
| Real Chromium and model | PASS | Task `47e81112-32ac-48da-8336-1b85ced1a278` used actual Chromium, the local API, Qwen and WinForms; only the development-login boundary was stubbed. In-memory history is not restart persistence. The final code revision was not re-exercised in Chromium during this document-only acceptance. |
| GitHub synchronization | PASS | Before this final documentation update, `ls-remote` verified `7522b8c1d3efe3bc6022c145301e46e97fc7deae`; Desktop 01/02 and prior Desktop 03 commits are ancestors. See [synchronization report](./WMTEWI-R12-C-DESKTOP-03-GITHUB-SYNC.md). |
| C20, Worker, production, QQ | PARTIAL | Evidence records no C20/production deployment, Worker re-registration or token rotation, or real QQ send during this work. No new remote production check was performed for final acceptance, so the current live state and changes by others are not independently established. |

### Desktop 04 handoff

Reuse the existing UIA observation, structured action executor, permission gates and local Qwen planner. Limit future work to explicitly authorized browser and office test windows; do not enable autonomous control until test-window attestation and control-client disconnect handling are enforced and verified. Preserve per-action confirmation, stale-state invalidation, bounded execution, safe stop, and evaluator-failure handling. Human review of candidate semantics, true DPI changes, and focus/late-control recovery remain separate unresolved checks.
