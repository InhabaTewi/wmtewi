# T09-12E-3R Dialogue Debug Create Session FK Hotfix

## Production Finding

During the T09-12E-3P authenticated browser acceptance, `POST /tewi/admin/dialogue-lab/debug-sessions` returned `500`. Cloud diagnosis identified `psycopg.errors.ForeignKeyViolation`.

## Root Cause and Fix

`DialogueDebugService.create()` added a `SessionRecord` and then added a `DialogueDebugSession` whose `session_id` references that record. The objects were linked only by the scalar session identifier, so PostgreSQL could flush the debug-session insert before the referenced session insert.

The service now adds and flushes the `SessionRecord` before adding the `DialogueDebugSession`. Both operations remain in the existing SQLAlchemy transaction and retain the existing single commit. A later failure still rolls back the pending transaction; the FK is preserved and has not been made nullable or bypassed.

## Migration and Data Disposition

- Migration: not required. The schema and foreign key already exist; this change only fixes write ordering.
- Data cleanup: not required. Failed inserts do not create a successful debug-session record.
- Production change: none. This document records a local source hotfix only.

## Tests

- `tests/test_dialogue_debug_api.py` covers the endpoint contract, owner isolation, send/clear flow, and safe projections using SQLite.
- `tests/test_postgres_dialogue_debug.py` is an opt-in PostgreSQL endpoint regression. It migrates a dedicated test database, calls the real create endpoint as an admin, verifies `201`, and confirms the persisted `DialogueDebugSession.session_id` references an existing `SessionRecord`.
- The PostgreSQL test requires `POSTGRES_INTEGRATION_URL` to begin with `postgresql+` and contain `test`; otherwise it skips with an explicit reason. It removes only its uniquely named test records.

## Staging Validation Plan

1. Build the candidate from the committed hotfix without applying it to production.
2. Apply existing migrations only to an isolated PostgreSQL staging database; no new revision is expected.
3. Authenticate through the approved staging browser path and create one test Dialogue Debug session with the default card and no provider/model override.
4. Confirm a `201` response, enabled composer, and safe session detail projection. Clear the test session with the phrase-gated UI action when available.
5. Preserve no credential, bearer token, cookie, raw prompt, or provider payload in validation evidence.

## Production Hotfix Plan

Production release requires separate approval. Deploy only the reviewed application artifact, without a migration, Nginx change, database change, or QQ/NapCat action. After deployment, rerun the approved browser validation for Debug create, test send, phrase-gated clear, and safe detail projections. Do not classify T09-12E-3P as passed for Dialogue Debug until that rerun succeeds.