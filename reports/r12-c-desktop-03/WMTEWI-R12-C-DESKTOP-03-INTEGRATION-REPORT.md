# WMTEWI R12-C Desktop 03 — Integration Report

## Result: PARTIAL

Branch: `feature/wmtewi-r12c-desktop-agent`

Starting HEAD: `185c2829792e63241d10b119a6f3c4ef612d9c5d`

AB-02 base: `c90384bad1bcf7c9d01e22fa1aa41455d8b29c29`

### Completed

- Added safe provider diagnostics for status/error codes, token counts, finish reason, truncation, and response hashes. Raw model responses and field values are not written to audit traces.
- Re-observes the authorized window after approval. A changed state fingerprint or target name invalidates the approval, records an audit event, and requires a fresh model plan and approval. A focused regression test verifies that the old action is not dispatched.
- Verified a real local-Qwen/Chromium/WinForms four-action task. UI Automation verified each field action and the final submit; the real form state matched the synthetic goal.
- Verified Qwen guidance in Observe mode: the model proposed a field action, the session ended `guidance_ready`, the action log remained empty, and the synthetic form stayed unchanged.
- Verified a real user correction cancels the previous plan, creates a new Qwen plan, obtains renewed authorization, and executes the corrected field actions. The final model response was `blocked`, so this task is partial rather than a success.
- Moved the isolated test window while an action awaited approval. The new runtime recorded `action_invalidated_by_state_change`, invalidated the prior approval, and replanned. Qwen then proposed an empty text entry inconsistent with the goal; the action was rejected and no input was dispatched.
- Full Python tests passed. Web tests passed (35); Web build passed. Web lint exited successfully with existing warnings.

### Remaining gaps

- The original D02 evaluator failure is not reproduced; its earlier trace did not retain an error code. A later real trace shows a valid Qwen `blocked` result after verified corrected actions, not a provider, JSON, or truncation failure.
- The exact AB-02 21-message histories are not present in the archived scenario matrices. The prior 7/7 result used prompt-only reconstructed context and is not an original-context regression.
- DPI switching, a completed autonomous-mode task, and three fully completed real-model scenarios were not verified.
- GitHub write authorization remains blocked. No push or PR was performed; see the GitHub sync report.

No C20 Core, production, R12-B, real QQ, training, or external provider operation was performed. The browser development-login endpoint was stubbed only; the Web UI, Desktop Agent API, local Qwen, and Windows test form were real.
