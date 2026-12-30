# Real Agent E2E

## Successful multi-step task

Task `47e81112-32ac-48da-8336-1b85ced1a278` ran in the isolated WinForms window `WMTEWI R12-C Desktop Agent Dynamic Test` through the real Chromium frontend, local Desktop Agent API, and local model `r12c09-qwen35-9b`.

- Natural-language goal produced four real actions: project text entry, priority selection, notes entry, and submit.
- All four action traces were `succeeded` and `verified` by UI Automation; the submit action was individually confirmed.
- Final evaluator returned `complete` after four completed steps.
- A separate local UIA check compared hashes for the three synthetic field values and confirmed the form's submitted state; plaintext values were not printed by the check.
- Model trace IDs: `dcfee711-f5eb-46dd-9c9d-5362ba22581f`, `1ba288b3-1862-4486-989e-f140e4363dab`, `f3a8cda7-a037-4e42-9b88-09f80b1e9672`, `14fde60c-db90-4b6b-931d-605d5e41e80a`, `54daa336-437c-4030-8406-692ef28e7ae0`.

The Web dev-login endpoint alone was stubbed with a synthetic local user. No desktop API response, planner result, Windows action, or form state was mocked.

## Additional real-model runs

- Autonomous task `394a79d9-0843-4b28-906c-4514b951f55d`: two real Qwen-planned actions completed and were UIA-verified. A changing layout invalidated one proposed action and triggered a new model plan; final project and priority values matched the synthetic goal, and submit remained unused. This test preceded the final interruption-race changes and the later fail-closed suspension of autonomous task creation.
- Corrected task `a4d47dbe-15b6-46f2-ad48-7eb0e4efd78b`: after one confirmed field action, the user cancelled the pending High selection and corrected the goal to Medium. Qwen replanned; a stale selection approval was invalidated and a fresh approval obtained. The second action succeeded, the model returned `complete`, and independent UIA checks confirmed both values and no submission. This task ran after the final interruption-race changes.
- Interruption task `504b8fed-9cbf-4452-a40b-5c869e742e0d`: pause, takeover, rejection of resume without reauthorization, explicit reauthorization, and emergency stop were exercised in Chromium. The real form stayed empty, with zero completed actions.
- Observe task `022b3d91-6f01-4686-9c5c-8ca1d34632ed`: Qwen proposed `type_text`; mode was `observe`, status was `guidance_ready`, action log count was zero, and the form had been reset and remained empty.
- User correction task `9d0e7250-8e1b-4569-b524-a065536490b5`: old plan cancelled, corrected Qwen plan produced, two authorized actions UIA-verified, then model returned `blocked`. The form matched the corrected project and priority values, but the Agent status was not success.
- Correction task `c3921e24-69a5-4af2-95c8-966688932522`: two approved field actions succeeded, then a second pre-dispatch state change exhausted the one-replan budget and stopped safely with `state_changed_before_execution`.
- Window movement task `d01c6da5-c201-4763-91e8-7477853e5d23`: stale approval invalidated and replanning occurred after real window movement. The replanned empty-text action was rejected; no action was dispatched.
- Additional movement task `9c0cd2f3-f0ef-4d8f-8571-ca7a6fab671e`: real Qwen replanned after movement, a fresh approval preceded the actual input, and independent UIA confirmed the desired value after the model returned complete. Other movement attempts ended in `model_blocked` or `local_qwen_invalid_structured_schema` despite a correct value; see the dynamic recovery report.

All model calls used the loopback Qwen deployment and UIA structure only. No screenshot was sent to an external provider.
