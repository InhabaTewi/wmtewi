# WMTEWI R12-C Desktop 01 Web Acceptance

## Test setup

Chromium used the local Vite page and loopback-only test API. The API identified its planner as `deterministic-test-fixture-not-a-model`; no mock was presented as a Qwen result and no production endpoint was used.

## Desktop workflow

- Selected the dedicated isolated form and started a collaborative task.
- Reviewed the plan and individually approved text entry, option selection and the local submit action.
- Paused and resumed a pending task; approval remained blocked while paused.
- Took over control, entered a synthetic value locally, then explicitly reauthorized. The agent re-observed/replanned and returned to a fresh approval state.
- Completed the form, refreshed Chromium, and confirmed the completed task and action history were restored while the API process remained running.
- Stopped a separate pending task with emergency stop; the page showed `stopped` and `emergency_stop`, with no input actions.
- Started observe mode; the page showed `guidance_ready` with no approval/input controls.

An initial repeat attempt reused a form that had already been submitted. The unchanged postcondition was recorded as `uncertain` / `action_result_not_verified`; no second submission occurred. The isolated form was restarted before the clean mobile run, and the original uncertain trace was retained.

## 390 CSS-pixel viewport

At `window.innerWidth = 390`, the collaborative form workflow completed through all three approvals. The final field value, selected option, submitted state and disabled submit control were checked through UIA. The browser document had `scrollWidth = clientWidth = 375` (the vertical scrollbar occupies the remaining viewport width); no overflowing DOM elements were found. Observe mode and emergency stop were also exercised at this viewport.

## Result and limitations

`DESKTOP_FRONTEND_E2E=PASS` and `MOBILE_390PX=PASS` for the constrained local fixture workflow. These results validate real browser-to-local-API-to-Windows-control interaction, not real-model planning, production use, arbitrary task coverage, or API state recovery after the API process itself restarts.
