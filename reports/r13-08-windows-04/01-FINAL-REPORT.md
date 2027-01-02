# R13-08 Windows-04: blocked before authentication

**Verdict: BLOCKED — not `READY_FOR_R13_09_QQ_DEVELOPMENT`.**

The public, unauthenticated network probe ran from the deployed R13-08 Core.
Neither key supplied in chat was used, stored, or provisioned. No provider
configuration was activated and no GPU handoff was attempted. Both pipelines
must be validated using fresh secrets entered by the operator in a hidden terminal.

| Result | 4sapi GPT | Official DeepSeek |
| --- | --- | --- |
| Direct DNS, TCP and TLS/SNI | Pass | Pass |
| Unauthenticated `/v1/models` | 401 HTTP/1.1 | 401 HTTP/1.1 |
| Approved by current Core's outbound policy | No | Yes |
| Account authentication and model discovery | Not run | Not run |
| Real generation and structured output | Not run | Not run |
| Tracked paid generation requests | 0 | 0 |
| Vendor tokens, actual charges, generation latency | Not measured | Not measured |

Preparation adds an explicit per-model test-user allowlist and candidate
deployment by Podman Secret reference. These changes do not alter the running
Core. Historical contract-provider results are not counted as real-provider results.

Regression: 417 passed, 5 skipped in the related backend suite; 42 frontend
tests and the `/tewi/` production build passed. Shell syntax and rejection
of invalid/duplicate secret references passed. Final checks verified the
unchanged contract-only candidate and R13-07 daily Core/Web, with the GPU still
held by R13-07.
