# WMTEWI R12-C Desktop 02 — Windows E2E

## Test surface

Used the dedicated local dynamic WinForms form from `scripts/windows_desktop_agent_dynamic_test_window.ps1`; no real office application or production window was targeted. During the browser run the form was PID 6556, HWND 20647094, observed at DPI 96. Project, Priority, and Notes controls reorder in response to field events.

## Results

- **UIA observation:** discovered the visible form controls and supplied current automation IDs, control types, bounds, enabled/offscreen state, and window identity to the local planner.
- **Dynamic re-planning:** changing Priority to Medium caused the form to rearrange. The action was re-observed and verified; Qwen then planned Notes from the new state.
- **Real input and verification:** Browser collaborative run executed and verified `select_option` and `type_text` after separate user approvals. The audit trace stores hashes and verification state, not field values.
- **Prior autonomous run:** four real actions were planned across five model calls; the synthetic Submit action required its own approval before completion.
- **Window move:** a real window movement/UIA geometry check passed in the prior Desktop 02 run.
- **DPI switch:** NOT_TESTED; the current window reported 96 DPI, and no system DPI setting was changed.
- **Reset fixture:** corrected the test form reset handler to restore its UIA accessible status name. Verified reset restored empty fields and an enabled Submit button.
- **Failure behavior:** a later post-action model evaluation failed. The task entered a terminal failed state rather than blindly repeating a form action. The previous trace did not preserve the provider error code; future failures now will.

## Status

Natural-language planning and real Windows input are proven on this isolated form. Full reliability, automatic recovery from model-evaluation errors, and DPI-change recovery remain **PARTIAL / NOT_TESTED**.
