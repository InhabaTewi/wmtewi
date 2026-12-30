# WMTEWI R12-C Desktop 01 Windows Control Verification

## Local test target

The test target was a dedicated synthetic WinForms form in the independent worktree. It was selected by its current HWND and process identity; no other application was controlled. The observed test window reported bounds of 864x539 at 96 DPI.

## Verified capabilities

| Capability | Result | Evidence |
|---|---|---|
| Visible windows and displays | PASS | UIA window listing and display metadata were retrieved locally. |
| Active/target window identity | PASS | Handle, process and title hash are checked; a selected target is revalidated before action. |
| UI Automation discovery | PASS | Edit, ComboBox and Button elements were found and matched by automation ID/control type. |
| Screenshot preview | PASS | The selected window was captured and shown in the local browser page; it was not persisted as an image. |
| Bounds and DPI | PASS | Window geometry/DPI were read and supplied to coordinate validation. |
| Mouse input | PASS | A real local click was performed and its UI state change verified. |
| Keyboard input | PASS | Synthetic Unicode text was entered through the real Windows input path. |
| Dropdown selection | PASS | A real option was selected through the UIA list item and read back from the ComboBox. |
| Submit action | PASS | Submit required a separate confirmation; the local form's submitted state and disabled button were verified. |
| Stale coordinates | PASS | The executor rejects coordinates whose observed bounds/DPI no longer match. |
| Other-window action | NOT_TESTED | No action was sent to any non-test application. |

The final mobile-browser run also completed the same isolated form task. UIA readback confirmed the expected synthetic value, selected option, submitted status and disabled submit control without printing the form value into the audit log.

## Known gaps

This session did not deliberately change display scaling or move the test window mid-action. It did not exercise custom-drawn UI, game surfaces, secure desktops, elevated applications, or arbitrary programs. Coordinate support is deliberately secondary to UIA element targeting.
