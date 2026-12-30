# WMTEWI R12-C Desktop 01 Four-Candidate Fix

## Evidence and change

The AB-02 real-model scenario matrix recorded four complete sets out of seven. A factual scenario returned four candidates, but one was a duplicate and generation failed with `four_distinct_candidates_required`. The failures were not resolved by the earlier prior-candidate-in-prompt experiment.

The generator now requests one structured `CandidateSetResponse` containing exactly four replies and explicit `direct`, `warm`, `contextual` and `alternative` strategies. The contextual strategy is selected based on the presence of retrieved knowledge/history. The shared response is retained in the interaction trace with request/response hashes and model metadata. Existing checks still reject empty/oversized text, duplicate strategies and lexical near-duplicates.

## Validation

- Generation/workflow regression tests pass as part of the 209-test Python suite.
- Schema requires exactly four candidates and test coverage verifies a single provider call and persistence of the shared response trace.
- No candidate was copied or synthesized to fill a missing slot.
- No retry loop was added.

## Acceptance

`FOUR_CANDIDATES_7_OF_7=BLOCKED`; `INDEPENDENT_COMPLETENESS=BLOCKED`; `CANDIDATE_DIVERSITY=PARTIAL`. The local Qwen API was reachable but its credential file did not meet the private ACL check. No credential was read, used, or modified, so the real-model regression could not be run. Strategy labels and the `SequenceMatcher` threshold are not proof of semantic diversity or quality.
