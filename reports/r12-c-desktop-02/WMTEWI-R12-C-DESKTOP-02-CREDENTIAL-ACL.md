# WMTEWI R12-C Desktop 02 — Credential ACL

## Result

**PASS — existing protected local model credential retained.**

- Existing key file: `C:\Users\A\AppData\Local\WMTEWI\R12-C\worker-identity\r12c09-model-api.key`
- Desktop 01 inspection confirmed the expected file and owner/ACL checks passed for the current authorized local identity.
- This phase did not print, copy, rotate, or change the file or its ACL.
- The Qwen planner used the key only in local process memory to call `127.0.0.1:25109`; the file itself was not uploaded or added to source control.
- No Worker token, shared service token, or desktop-action credential was used as a substitute.

The 1×1 image capability probe also used the existing local key without exposing it. No credential content appears in the probe output or candidate evidence. No ACL relaxation was needed.
