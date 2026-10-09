# T09-19 Production Import Transaction Plan

## Preconditions

- Final execution authorization is recorded with [T09-19_PRODUCTION_IMPORT_APPROVAL_CHECKLIST.md](T09-19_PRODUCTION_IMPORT_APPROVAL_CHECKLIST.md).
- Managed Neo4j binding has been approved and verified.
- A fresh production backup is complete and its checksum passes.
- `scripts/t09_19_production_import_preflight.sh --backup <fresh-backup-directory>` passes.
- Production Alembic revision is upgraded from the observed `20261006_0016` to the staging-proven target `20261008_0018` before Fixed QA verification. This schema migration requires its own approved change step after the fresh backup and before import.
- Public Core readiness is healthy before the transaction.

## Batch Order

1. Run importer dry-run against the approved sanitized artifact directory.
2. Import cards with `card_id` upsert.
3. Import memory atoms with deterministic UUID upsert.
4. Import `legacy:` sessions.
5. Import stable-ID messages.
6. Retain turns as archive artifacts; do not create additional live prompt-context behavior.
7. Import graph facts to the managed Neo4j character scope.
8. Register state archive/runtime-seed artifacts only; do not update active configuration.
9. Register trace checksum archives only; do not insert trace payloads into live audit tables.

## Verification

- Capture pre-import and post-import counts for cards, memory atoms, sessions, and messages.
- Confirm the delta matches the artifact plan: 3 cards, 94 atoms, 12 sessions, and 190 messages, subject to idempotent pre-existing records.
- Confirm graph summary reaches 128 nodes for the intended character scope.
- Confirm Dialogue Debug returns `graph_memory_context` with source marker `graph_memory`.
- Confirm Fixed QA remains the response source for its fixed assertion.
- Re-run the importer dry-run and one idempotent apply verification without increasing stable-ID counts.

## Failure and Rollback

1. Stop the transaction on any count, checksum, health, graph, Dialogue Debug, or Fixed QA mismatch.
2. Do not run an automatic destructive database restore.
3. Preserve logs and artifact checksums, then decide with the approved rollback owner:
   - configuration-only graph issue: remove graph config and restart the approved Core release;
   - importer data issue before commit: rollback the open transaction;
   - importer data issue after commit: use stable IDs to remove only the approved migration scope, or restore only after an explicit restore decision;
   - graph issue: disable graph backend configuration first; retain graph data for diagnosis.
4. Verify public readiness after every rollback decision.