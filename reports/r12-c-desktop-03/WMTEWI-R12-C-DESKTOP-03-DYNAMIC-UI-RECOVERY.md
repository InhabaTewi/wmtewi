# Dynamic UI Recovery

## Approval-time state guard

`service.py` now takes a fresh UIA observation after approval and before dispatch. If the state fingerprint or target element name changed, it clears the approval, records `action_invalidated_by_state_change`, and requests a new plan. A bounded replan is used; a second state change safely fails rather than dispatching.

The focused unit regression changes the test window geometry while approval is pending. It asserts a new pending action ID, zero completed steps, zero dispatched actions, updated observation, and an audit record that the old user approval was invalidated.

## Real movement test

The exact isolated test window (PID 23460 / HWND 110497436) was moved by 60x40 screen pixels at 96 DPI while an action awaited approval. UIA bounds changed from `(360,315)-(1314,1019)` to `(450,375)-(1404,1079)`. The real trace recorded differing pre/fresh fingerprints, `state_change_reason=observation_fingerprint`, and `user_approval_invalidated=true`; the old action was not dispatched and Qwen replanned.

Qwen's new plan proposed an empty text entry inconsistent with the user's goal. The action was rejected; task ended `stopped` with zero completed steps. Thus stale-action prevention passed, but successful task recovery is **PARTIAL**.

## Not tested

- A real DPI switch was not attempted; no system-wide display setting was changed.
- Delayed-control appearance, disabled-control recovery, and a live foreground-loss recovery were not separately exercised in this phase.
