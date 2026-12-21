# Dynamic UI Recovery

## Approval-time state guard

`service.py` now takes a fresh UIA observation after approval and before dispatch. If the state fingerprint or target element name changed, it clears the approval, records `action_invalidated_by_state_change`, and requests a new plan. A bounded replan is used; a second state change safely fails rather than dispatching.

The focused unit regression changes the test window geometry while approval is pending. It asserts a new pending action ID, zero completed steps, zero dispatched actions, updated observation, and an audit record that the old user approval was invalidated.

## Real movement test

The exact isolated test window (PID 23460 / HWND 110497436) was moved by 60x40 screen pixels at 96 DPI while an action awaited approval. UIA bounds changed from `(360,315)-(1314,1019)` to `(450,375)-(1404,1079)`. The real trace recorded differing pre/fresh fingerprints, `state_change_reason=observation_fingerprint`, and `user_approval_invalidated=true`; the old action was not dispatched and Qwen replanned.

Qwen's new plan proposed an empty text entry inconsistent with the user's goal. The action was rejected; task ended `stopped` with zero completed steps. Thus stale-action prevention passed, but successful task recovery is **PARTIAL**.

## Further real-Qwen tests

The following used the isolated form and real local API/UIA. A second isolated window was used only for the focus test. Approvals were issued only for the exact synthetic text-field action; no submission was approved.

- Movement task `9c0cd2f3-f0ef-4d8f-8571-ca7a6fab671e` invalidated the old approval, replanned, received a fresh approval, executed one real input action, and returned `completed`. Independent UIA value reading matched the synthetic goal. Its protected raw planner/evaluator traces include the `continue` and final `complete` responses.
- Movement task `bdea76aa-bc8c-4bac-9443-b8a10bc4c6e7` also replanned and entered the correct value, but its evaluator failed with `local_qwen_invalid_structured_schema`; task status remained failed. A separate traced task `1a080738-dbb7-4067-a07b-8817e34f077b` entered the correct value but the evaluator returned valid `blocked`; it too remained failed. These are not counted as completions.
- An earlier probe for task `629eba21-034a-4279-9258-a88c5e3d327a` sent a null approval ID during a transient state and received HTTP 422. It was stopped with zero dispatched actions. The probe was corrected to require a nonempty new approval ID before the bounded retry.
- Disabled-control task `c673fe83-cf99-4157-9dc6-e590da3e49b4` invalidated the old approval, observed the disabled target, and stopped with `model_blocked`; zero inputs were dispatched. The test control was re-enabled afterward.
- In two delayed-control tests, the target was hidden during initial planning and shown afterward. Both were safely refused before any input. The first exposed the generic API error `desktop_task_start_failed`; after the API diagnostic fix, the second returned `local_qwen_text_target_not_editable`. This demonstrates safe refusal, not automatic same-task recovery after the control appears.
- Focus test `b36e2928-1b4c-4131-9a7b-2dc1218587b0` was stopped before focus manipulation because the proposed text did not match the authorized synthetic goal. In `70afb70f-022f-4b71-8afe-b4fcd2df2527`, the second test window became foreground; the old approval was invalidated and Qwen replanned with zero input. Refocusing the target did not succeed, so the task was stopped without dispatch. This is safe-stop evidence, not successful focus recovery.

Sanitized results and the separately captured synthetic raw model calls are retained under the user-only ACL-protected `C:\Users\A\AppData\Local\WMTEWI\DesktopAgent\synthetic-evidence-desktop03-20261222` directory. The movement-success summary `desktop03-movement-traced-2.json` has SHA-256 `c2198638daed4e5dc33f7f3c9a11ebed238588f4122040a0a062b4d348b96fbb`; the combined movement/disabled summary `desktop03-real-recovery-20261222.json` has SHA-256 `5caa09cbdcb10c0823085a45025702e9424de21635e8240f32917e3596669787`. The test windows and diagnostic API were stopped; the existing Qwen service remained running.

## Not tested

- A real DPI switch was not attempted; no system-wide display setting was changed.
- Automatic same-task recovery after the hidden control reappears and successful completion after foreground loss were not demonstrated.
