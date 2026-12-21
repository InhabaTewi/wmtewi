# WMTEWI R12-AB-01 Preference Evaluation

## Evaluated behavior

The rule-based ranker is versioned as `r12b-rules-v2`. A preference signal is
kept in its own scope and is not exposed to generation/ranking until it has at
least two consistent observations. This limits immediate over-learning from one
candidate choice. Explicit edit and reject decisions are retained as feedback;
the rejected-all signal informs later generation instructions. Preference
versions can be rolled back.

## Fixed synthetic check

`tests/test_r12_review_workflow.py::test_preference_effect_requires_two_feedback_and_can_be_rolled_back`
uses fixed short and detailed replies:

- After one accepted concise reply, the active snapshot has no preference signal.
- After a second consistent choice, the concise signal is active and the concise
  candidate ranks above the detailed candidate.
- Rolling the preference scopes back to version 1 removes the active signal.

This is a deterministic offline ranking test, not a model-quality benchmark or a
measure of long-term user satisfaction. The test covers consistency threshold,
ranking impact, and rollback; it does not establish that real conversations will
improve.

## Limitations

- No real user preference history was imported or evaluated.
- No training or QLoRA was started.
- Rule-based feature signals are heuristics; the fixed synthetic set does not
  cover every Persona, topic, or model mode.
- Rejection feedback is preserved and can alter later instructions, but real
  behavioral improvement must be checked with a larger held-out set and consented
  user evaluation.

Status: `PREFERENCE_DATA_CAPTURE=PASS` in isolated tests;
`PREFERENCE_RANKING_EFFECTIVE=PASS` for the deterministic offline case;
real-user improvement is `NOT_TESTED`.
