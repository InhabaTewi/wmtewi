# WMTEWI R12-AB-01 Integration Report

## Result

This change restores the existing Web review workflow and closes several review,
outbox, and preference-safety gaps. It is an isolated source-code candidate, not
a production or staging deployment. The full product acceptance goal is **PARTIAL**:
browser/API review was exercised with synthetic data, but no real model inference,
real QQ transport, or active C20 deployment was used.

## Scope and changes

- Restored the existing React Web application and exposed its administrator-only
  R12 review console.
- Kept candidate selection, editing, explicit confirmation, and Outbox delivery
  as separate states. A sent receipt requires a stable external message ID.
- Allowed retry only for a known `failed` Outbox record with no external message
  ID; `unknown` delivery remains non-retryable.
- Added Alembic revision `20261222_0037` to persist and uniquely constrain
  `(connection_identity, external_message_id)`.
- Added confirmed, identity-matched session memory and unbound public knowledge
  to frozen candidate context. Private collection search fails closed until an
  authorized QQ-principal mapping exists.
- Added a two-observation preference threshold and versioned rule ranker
  `r12b-rules-v2`.
- Added proactive speech as a review-only task; it creates no Outbox item before
  an explicit human decision.
- Removed fixed E2E account passwords from source. Account-management E2E now
  requires explicit environment opt-in.
- Updated the Vite lock entry to a patched semver-compatible release. `npm audit`
  now reports zero vulnerabilities.

## Verification

- Python suite: **all tests passed**.
- Web unit tests: **35 passed**.
- Web production build and TypeScript check: **passed**.
- Review-console mock browser tests: **6 passed**.
- Live Chromium workflow: **1 passed** against local Vite + a synthetic FastAPI /
  SQLite harness. It covered four rendered candidates, frozen context, selection,
  edit-draft recovery after refresh, explicit confirmation, synthetic Outbox
  claim/result, persistent message ID, proactive review without an Outbox, and
  a 390 px overflow check.
- Migration `20261221_0036` to `20261222_0037`: passed on a throwaway SQLite
  database with one synthetic pre-existing Outbox row.
- `npm audit`: zero vulnerabilities after updating Vite.
- Frontend lint exits successfully with React-rule warnings, including an
  async-loading state-update warning in the review UI and warnings in restored
  modules; see the Web Acceptance report.
- The source commit exists locally, but GitHub sync is blocked: outbound HTTPS
  could not connect to `github.com:443`; no remote branch or PR was created.

## Acceptance boundary

The browser E2E used four synthetic candidate drafts and a synthetic transport
receipt. It does **not** prove Qwen/LOCAL_ONLY inference, Persona correctness for
the active C20 deployment, live embedding retrieval, real user satisfaction,
private-knowledge authorization, actual QQ delivery, or production readiness.
No training, real QQ sends, active staging deployment, or production operation
was performed. The active runtime version was not independently inspected in
this turn; this source change was not deployed.

Detailed evidence:

- [Function inventory](WMTEWI-R12-AB-01-FUNCTION-INVENTORY.md)
- [Chat E2E](WMTEWI-R12-AB-01-CHAT-E2E.md)
- [Preference evaluation](WMTEWI-R12-AB-01-PREFERENCE-EVALUATION.md)
- [Persona verification](WMTEWI-R12-AB-01-PERSONA-VERIFICATION.md)
- [Web acceptance](WMTEWI-R12-AB-01-WEB-ACCEPTANCE.md)
- [GitHub sync](WMTEWI-R12-AB-01-GITHUB-SYNC.md)
- [Verification JSON](WMTEWI-R12-AB-01-VERIFICATION.json)
- [Rollback](WMTEWI-R12-AB-01-ROLLBACK.md)
