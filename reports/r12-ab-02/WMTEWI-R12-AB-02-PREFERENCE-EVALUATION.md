# WMTEWI R12-AB-02 Preference Evaluation

## Method

The fixed synthetic workflow tests exercise stored review feedback, the existing rules-based ranker, and version rollback. Preference learning here means feedback-driven candidate re-ranking and prompt hints; it does not modify model weights.

## Evaluation matrix

| Case | Result |
|---|---|
| No feedback | Baseline ranking remains unchanged. |
| One candidate choice | No preference signal is activated before the two-observation threshold. |
| Two consistent concise choices | A concise signal activates and ranks the concise candidate ahead of a longer candidate. |
| Conflicting one-off concise/detailed choices | Neither verbosity preference activates; no single conflicting vote dominates. |
| Explicit edit | The original selected candidate and edited final text remain separate; removing a recognized service ending records `explicit_edit` evidence. |
| Reject all | Two explicit `not_send` decisions activate a `rejected_all` hint for later candidate generation. |
| New conversation, same group/user | The intended group-user profile is available in a distinct session scope. |
| Rollback | Restoring preference version 1 removes the later activated signal from the snapshot. |

Tests: `test_preference_effect_requires_two_feedback_and_can_be_rolled_back`, `test_conflicting_preference_feedback_does_not_activate_a_verbosity_rule`, and `test_edited_and_rejected_feedback_are_captured_with_confirmation_threshold` in `tests/test_r12_review_workflow.py`.

## Limits

The scoring change is proven against fixed synthetic candidates. The browser flow exercised real model generation and feedback capture, but did not run a controlled real-Qwen before/after preference experiment across a new conversation. No claim is made about real-user satisfaction, persistent quality improvement, or model training.
