# WMTEWI R12-C Desktop 02 — Browser E2E

## Setup

Real Chromium used the local development-only Desktop Agent view at `http://127.0.0.1:5174/#/desktop-agent-test`, proxied to the local API at `127.0.0.1:8765`. The selected target was the synthetic dynamic WinForms form. Qwen calls went only to `127.0.0.1:25109`.

## Scenarios executed

1. **Observe guidance:** Qwen returned three UIA-targeted suggestions. Status became `guidance_ready`; the execution log remained empty despite the model proposing actions.
2. **Correction and collaboration:** Qwen initially planned High/Original. The browser correction changed the goal to Medium/Corrected, required a fresh authorization checkbox, stopped the old plan, and showed the revised plan. Pause preserved the pending approval; resume returned to the same approval gate. Two approved actions were executed and independently UIA-verified.
3. **Model failure:** after the second action, post-action Qwen evaluation failed. The backend entered `failed` with `model_evaluation_failed`; no action was blindly repeated. The original run omitted the underlying provider code. A code change now records that stable code and an audit event.
4. **Takeover and emergency stop:** a new pending action was taken over before execution; the UI showed `taken_over`. Reauthorization caused a fresh Qwen plan and returned to the approval gate. Emergency stop then produced `stopped / emergency_stop` with no action logged.

## Persistence and limitations

The view uses `sessionStorage` only to restore the current task ID after a page refresh. The service task registry is in memory; this is not durable restart recovery. A full collaborative task did not complete because of the model-evaluation failure. Browser acceptance is therefore **PARTIAL**, not a claim of a reliable end-to-end pass.
