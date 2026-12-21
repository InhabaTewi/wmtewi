# WMTEWI R12-C Desktop 02 — Four Candidate Regression

## New real-Qwen run

Used `ProviderRouterReviewCandidateGenerator` with the existing Qwen model and the repository's `_candidate_is_distinct` validator. All calls were loopback-only and used synthetic prompts.

| Set | Result | Scope |
|---|---:|---|
| Seven preserved AB-02 prompt texts | 7/7 four-candidate structured sets; all passed string-distinctness validation | Minimal reconstructed context, **not** the original 21-message snapshots |
| Independent synthetic set | 10/10 four-candidate structured sets; all passed string-distinctness validation | Ten distinct synthetic prompts and explicitly declared synthetic memory/knowledge context |

- Model: `r12c09-qwen35-9b`
- Calls: 17; one structured call per case, no retries or candidate copying.
- Per-call latency: P50 2370 ms, P95 2983 ms, min/max 1119/2983 ms.
- Raw candidate text, strategy, SHA-256, latency, status, and test scope are preserved in [`candidate-runs.json`](./candidate-runs.json).

## Interpretation

This is not a pass of the exact AB-02 full-context seven-case regression. The archived full-context run remains the authoritative baseline at 4/7; its factual, non-reply, and long-context cases failed the four-distinct-candidate requirement. The new prompt-only 7/7 result is useful evidence but does not replace that baseline.

The repository's character-similarity validator passed all 17 new cases. That does **not** establish semantic diversity or persona quality. Qualitative review still found unnecessary follow-up questions in the no-follow-up scenario and service-like phrasing in an acknowledgement response. Human semantic adjudication remains PARTIAL. No candidate-generation code was changed in this phase.
