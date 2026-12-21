# WMTEWI R12-AB-02 Integration Report

## Scope and safety

Work was performed in `D:\AIGC\wmtewi-r12ab-dev` on `feature/wmtewi-r12ab-chat-preference`. The test API used a private SQLite database and loopback-only Qwen/GTE endpoints. QQ outbound was disabled. No active C20 Core, production Persona, real QQ conversation, Worker registration, or training job was changed or invoked.

## Acceptance status

| Check | Status | Evidence |
|---|---|---|
| AB01_SOURCE_PRESERVED | PASS | Existing AB-01 commits remain ancestors of the branch. |
| GITHUB_PUSH_VERIFIED | PASS | Source commit `817f2082d522e3d266a07401dcde0915931aa990` was read back after its push and remains an ancestor of the evidence/report commits. |
| REAL_QWEN_FOUR_CANDIDATES | PARTIAL | Real API/browser passive and proactive cases each produced four valid candidates; only 4/7 general scenarios passed the distinct-candidate validator. |
| FOUR_CANDIDATE_DIVERSITY | PARTIAL | Factual/knowledge answers can still be near-duplicates despite passing the validator in the browser case. |
| PERSONA_ACTUAL_VERSION | PARTIAL | The active candidate Persona was synthetic `inaba/r12b-synthetic-001`; canonical/production Persona behavior was not tested. |
| REAL_GTE_KNOWLEDGE_INJECTION | PASS | Real GTE retrieval was matched and its chunk references appeared in each Qwen candidate Trace. |
| KNOWLEDGE_ANSWER_GROUNDED | PASS | The synthetic answer contained `AZ-7314`, the retrieved document's marker. |
| SUBJECT_ISOLATION | PASS | Synthetic A/B memory and history remained isolated; a public search did not return B's private marker. |
| BROWSER_REAL_MODEL_E2E | PASS | Chromium exercised the real isolated API and Qwen/GTE on desktop and at 390px. |
| HUMAN_APPROVAL_GATE | PASS | Selection alone did not send. Passive and proactive sends entered Outbox only after a human confirmation. |
| OUTBOX_IDEMPOTENCY | PASS | Duplicate decisions, stable message IDs, safe FAILED retry, and non-reclaimable UNKNOWN outcomes are covered by workflow tests. |
| ACTIVE_SPEECH_REVIEW | PASS | A real-model proactive review had no Outbox before approval; mobile approval created a pending synthetic Outbox item. |
| PREFERENCE_FEEDBACK_CAPTURE | PASS | Candidate choices, edits, and repeated reject-all feedback are recorded and tested. |
| PREFERENCE_RANKING_CHANGED | PARTIAL | Deterministic two-feedback ranking changed and rollback passed; a real-model subsequent-turn preference effect was not measured in browser E2E. |
| MOBILE_390PX | PASS | Candidate selection, edit, refresh restoration, confirmation, and overflow checks passed. |
| ACTIVE_C20_UNCHANGED | PASS | Only the isolated local API/SQLite harness was used; no C20 deployment or database was changed. |
| REAL_QQ_NOT_SENT | PASS | The browser's synthetic `sent` receipt was a test API result with a synthetic message ID, not QQ delivery. |
| TRAINING_NOT_STARTED | PASS | No training or QLoRA task was launched. |

## Implemented and verified

- Added per-candidate Qwen request/response Trace metadata, hashes, model identity, elapsed time, and Persona/memory/knowledge references.
- Persisted failed provider-attempt Traces and released the generation lease on structured-output failure.
- Added an opt-in provider request parameter used only to disable Qwen3.5 internal thinking for review generation; ordinary provider calls retain their prior payload.
- Added focused tests for provider compatibility, failed-attempt Trace behavior, no-send decisions, feedback thresholds, contradictory feedback, edits, reject-all, new conversations, rollback, and Outbox state transitions.
- Updated the live Chromium harness to use explicitly supplied synthetic credentials and exercise mobile review with the real local model.

## Remaining gaps

1. The seven-case real-model matrix accepted four complete sets; factual, non-reply, and long-context prompts still produced duplicates. The non-reply case therefore did not reach a valid review event.
2. Even accepted knowledge candidates can be semantically similar. The lexical duplicate check is not proof of meaningful strategic diversity.
3. Qwen was called through the direct loopback provider path, not through the Core inference-job/Windows Worker queue.
4. The active Persona was synthetic; production Persona approval, canonical character quality, and model-mode parity remain unverified.
5. EXTERNAL_ONLY and HYBRID_AGENT were not exercised. Real user satisfaction and long-term preference benefit cannot be inferred from synthetic feedback.
6. This branch was not deployed to C20. Current staging runtime and this GitHub source revision remain separate.

See the linked real-model, knowledge, browser, preference, and Persona reports in this directory for evidence and limitations.
