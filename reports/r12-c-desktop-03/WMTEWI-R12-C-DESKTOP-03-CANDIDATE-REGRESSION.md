# Four-Candidate Regression

## Original AB-02 context

The archived matrices do not contain the full messages, but a retained synthetic AB-02 SQLite evidence database was subsequently found in the session workspace. For each v3 scenario, all four stored candidate SHA-256 values matched exactly one event in that database. Each matching event retains a 21-message frozen snapshot; all seven include the original synthetic Persona (`r12b-synthetic-001`), whose prompt SHA-256 matches `7d0252b389f2b69c1c1e7574bd4c7ac875c6b7896a7c130e2aa0a7cc2fc548bf`. All seven recorded knowledge retrieval as `not_configured`; no missing GTE result was substituted. An owner-only copy is retained as `C:\Users\A\AppData\Local\WMTEWI\DesktopAgent\synthetic-evidence-desktop03-20261222\ab02-candidate-v9-source.sqlite`; SHA-256 `2afdf07b5295d829582f14c8d9b2645d3b781888d4553988fc01686cddaa8f56d`.

Replayed all seven exact frozen snapshots through the current candidate generator and the existing loopback Qwen deployment. The request message arrays were checked against the snapshots: the current generator appends its new instructions to the original system message and preserves the remaining 20 messages exactly. All seven generated four schema-valid, string-distinct candidates. There were seven model calls, no retries, HTTP 200 and `finish_reason=stop` throughout; mean latency was 2,675.9 ms and nearest-rank P95 was 2,974 ms. Prompt tokens ranged from 750 to 760 and completion tokens from 148 to 199.

The original archived baseline was 4/7. This is an original-**context** regression, not an identical-request or identical-strategy replay: AB-02 issued four separate strategy calls, whereas the current code requests four strategies in one structured call. The same model alias and `enable_thinking=false` were verified; identical underlying server sampling defaults and binary/model state at both times were not established. Persona and frozen memory are retained in the original system message. No GPU resource measurement was collected for this run.

The complete recovered snapshots, actual request payloads without authorization headers, raw responses, trace IDs, token usage, candidate results and all seven outcomes are in the user-only ACL-protected file `C:\Users\A\AppData\Local\WMTEWI\DesktopAgent\synthetic-evidence-desktop03-20261222\candidate-original-context-20261222.json`, SHA-256 `254cb4b40257b4b3bdf0b987c71ed8b124aa98850823f54d6d3a527cabc5794c`. These records are not committed.

The earlier Desktop 02 prompt-only 7/7 run and independent synthetic 10/10 run remain separate results, not evidence for the original context.

## New independent real-model run

Ten new synthetic scenarios were executed with the existing local Qwen model and real candidate generator. All ten returned four structured candidates; nine passed the repository's string-distinctness validator (90%). The remaining unit-conversion case included an exact duplicate and near-equivalent variants. No case was omitted or retried.

The ten calls averaged 2,844.9 ms; nearest-rank P95 was 3,401 ms. Each completed with HTTP 200 and `finish_reason=stop`; prompt tokens ranged from 199 to 206 and completion tokens from 137 to 236. No GPU resource measurement was collected.

Full synthetic requests, raw model responses, candidates, model IDs, trace IDs, timings, token counts, and all failed as well as successful cases are preserved in the user-only ACL-protected Windows directory `C:\Users\A\AppData\Local\WMTEWI\DesktopAgent\synthetic-evidence-desktop03-20261222`. SHA-256 of `candidate-independent-20261222.json`: `46a0b959e82cfd660123957b4e6de65ec7f3dccaefba2b3f0b5daec40197d9e4`. This raw evidence is intentionally not committed.

## Diversity and quality assessment

String-distinctness does not establish semantic diversity or quality. The unit-conversion answers convey the same fact; the calendar case also has little substantive variety despite passing the string validator. In the no-question case, two candidates nevertheless ask questions. In the restricted-ingredients case, candidates introduce unspecified ingredients and one proposes an unsafe preparation. The recovered-context outputs have not received an independent human semantic or Persona review. They require human review and must not be treated as approved responses. Candidate-generation code was not changed in this phase.

| Metric | Result |
|---|---|
| AB-02 21-message original-context rerun, current strategy | 7/7 structured and string-distinct; semantic review pending |
| Prompt-only preserved cases | 7/7 (prior D02 evidence; reconstructed context) |
| New independent synthetic cases | 10/10 structured; 9/10 distinctness validator |
| Semantic diversity review | PARTIAL |
