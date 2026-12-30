# WMTEWI R12-AB-01 Function Inventory

Status distinguishes source presence from end-to-end acceptance.

| Area | Finding | Status |
|---|---|---|
| Four-candidate generation | Provider-router generator requests four drafts and rejects invalid/duplicate sets. Live test supplied synthetic drafts; no real inference was made. | PARTIAL |
| Candidate state | Review event, generation, decision, and Outbox state are persisted separately. | PASS |
| Selection and editing | Selected candidate ID and edited final text are retained independently. | PASS |
| Human-send gate | The browser requires explicit final confirmation. Selection alone does not create a send request. | PASS |
| Delivery lifecycle | Outbox claim/result records delivery state and external message ID. Only a known failed row with no ID can be retried. | PASS |
| Proactive speech | Admin can create a proactive review event; it remains `review_pending` and has no Outbox until a human approves it. | PASS (synthetic E2E) |
| Preference data | Decision, selected candidate, edited text, rejection, scope, model/Persona metadata, and timestamps are persisted. | PASS (tests) |
| Preference use | Rule ranker uses versioned signals after two consistent observations; deterministic ranking and rollback are tested. | PASS (offline) |
| Persona | Active Persona ID/version is frozen into the event context. Correctness against the currently active R12-C Persona was not checked. | NOT_TESTED |
| Memory | Context includes only confirmed, matching-subject/session memory when channel identity matches. Mismatched identity is tested to exclude history/memory. | PASS (synthetic DB) |
| Knowledge | Context includes evidence from unbound public knowledge. A principal-bound collection is rejected without a QQ-principal mapping. The live test used a synthetic provider, not GTE. | PARTIAL |
| Chat history | Existing Web session/history modules were restored; live acceptance checked review draft and decision persistence, not all chat history screens. | PARTIAL |
| Model modes | Provider-router paths exist in source. LOCAL_ONLY, EXTERNAL_ONLY, and HYBRID_AGENT were not called in this acceptance. | NOT_TESTED |
| Web admin | Review/preferences UI is reachable from the administrator console. Other management pages were restored but not fully re-accepted. | PARTIAL |
| Android | No Android client directory was present in the isolated development worktree inspected for this task. | NOT_FOUND |
| QQ transport | The test used the synthetic Outbox consumer interface only. No real group/private message was sent. | NOT_TESTED |
| Training | No training or QLoRA process was started. | PASS (not started) |

## Relevant implementation

- Candidate generation: `packages/reviews/generation.py`
- Review and frozen context: `packages/reviews/service.py`
- Provider-backed passive review ingress: `apps/control_api/main.py`
- Review APIs: `apps/control_api/reviews.py`
- Preference signals/ranking: `packages/reviews/preferences.py`
- Outbox external message ID migration: `migrations/versions/20261222_0037_r12_review_outbox_message_id.py`
- Web review surface: `apps/web/src/R12ReviewView.tsx`
