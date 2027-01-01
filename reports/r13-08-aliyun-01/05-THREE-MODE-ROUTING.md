# Three-mode routing

The deployed Web exposes `LOCAL_ONLY`, `EXTERNAL_ONLY` and `HYBRID_AGENT`.
Acceptance uses synthetic accounts and the isolated contract endpoint only.

| Mode | Evidence | Result |
|---|---|---|
| `LOCAL_ONLY` | With no local Worker configured, the request returned 503 and the contract Provider request count did not increase. | No silent external fallback; local completion unavailable. |
| `EXTERNAL_ONLY` | Authorized one-time current-question chat completed through the contract Provider; response/history survived refresh. | Passed for this contract scenario. |
| `HYBRID_AGENT` | Candidate has no local Worker. The required local-final-answer path was not available. | Incomplete; do not claim hybrid completion. |

No real RTX Worker or paid Provider was used. Full mode-by-mode cases for
math, code, long text, memory, knowledge, timeouts and local failures remain
for the Windows integration phase.
