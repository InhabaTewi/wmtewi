# Four-Candidate Regression

## Original AB-02 context

The v3 and v4 archived matrices contain seven scenarios and record 21 context messages per scenario, but contain no message/history arrays. The exact 21-message contents therefore cannot be reconstructed from these artifacts without inventing context. No claim of an original-context rerun is made. The archived full-context baseline remains 4/7.

The earlier Desktop 02 report records a real-Qwen prompt-only run at 7/7 and an independent synthetic run at 10/10 (17 calls total, one call per case, no retries or copying). These are not substitutes for the missing original histories.

## New independent real-model run

Ten new synthetic scenarios were executed with the existing local Qwen model and real candidate generator. All ten returned four structured candidates; nine passed the repository's string-distinctness validator (90%). The remaining unit-conversion case included an exact duplicate and near-equivalent variants. No case was omitted or retried.

The ten calls averaged 2,844.9 ms; nearest-rank P95 was 3,401 ms. Each completed with HTTP 200 and `finish_reason=stop`; prompt tokens ranged from 199 to 206 and completion tokens from 137 to 236. No GPU resource measurement was collected.

Full synthetic requests, raw model responses, candidates, model IDs, trace IDs, timings, token counts, and all failed as well as successful cases are preserved in the user-only ACL-protected Windows directory `C:\Users\A\AppData\Local\WMTEWI\DesktopAgent\synthetic-evidence-desktop03-20261222`. SHA-256 of `candidate-independent-20261222.json`: `46a0b959e82cfd660123957b4e6de65ec7f3dccaefba2b3f0b5daec40197d9e4`. This raw evidence is intentionally not committed.

## Diversity and quality assessment

String-distinctness does not establish semantic diversity or quality. The unit-conversion answers convey the same fact; the calendar case also has little substantive variety despite passing the string validator. In the no-question case, two candidates nevertheless ask questions. In the restricted-ingredients case, candidates introduce unspecified ingredients and one proposes an unsafe preparation. The outputs therefore require human review and must not be treated as approved responses. Candidate-generation code was not changed in this phase.

| Metric | Result |
|---|---|
| Exact AB-02 21-message rerun | BLOCKED: original histories unavailable |
| Prompt-only preserved cases | 7/7 (prior D02 evidence; reconstructed context) |
| New independent synthetic cases | 10/10 structured; 9/10 distinctness validator |
| Semantic diversity review | PARTIAL |
