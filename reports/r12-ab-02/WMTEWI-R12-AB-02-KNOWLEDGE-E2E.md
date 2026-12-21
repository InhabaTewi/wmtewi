# WMTEWI R12-AB-02 Knowledge E2E

## Synthetic knowledge path

Evidence is in `real-model-knowledge-strategy-v2-evidence.json` and `browser-live-evidence-mobile.json`.

1. A UTF-8 synthetic document stated that the fictional test facility's marker was `AZ-7314`.
2. The real local GTE endpoint generated and persisted its 1536-dimensional embedding.
3. The review path performed retrieval with `status=matched`, scope `unbound_public`, and a recorded chunk/document reference.
4. The retrieved chunk was included in the frozen generation context and referenced by each candidate Trace.
5. Real Qwen candidates returned the marker and cited the synthetic record. The successful knowledge strategy run had four valid candidates and four candidate Traces.

## Isolation

- Synthetic subject A's memory/history were present only in A's context.
- Synthetic subject B's private marker was present only in B's context.
- A public collection query for B's marker returned no private marker.
- Browser passive candidate Traces retained their session memory and retrieved knowledge references.

## Limits

This verifies the local SQLite/API development path and synthetic identities, not production collection ACLs or the Core-to-Worker inference queue. A successful retrieval is not evidence that every free-form answer is grounded; the seven-scenario matrix still contained a long-context duplicate failure.
