# T09-11D-5 Memory Workspace Delete / Clear

## Scope

D-5A introduces an admin-only delete contract for `atom` records only. It reuses `MemoryAtomRecord.valid_to` as the existing lifecycle marker, so delete is a reversible soft delete rather than a physical removal. Default Memory Workspace atom, timeline, and relationship projections exclude inactive atoms. Links, raw turns, training examples, and source content are not deleted or changed.

`GET /admin/dialogue-lab/memory-workspace/{view_type}/{record_id}/delete-schema` exposes only safe atom metadata, a current record hash, `DELETE_MEMORY_RECORD`, and soft-delete capability. Timeline, relationships, turns, and training examples return `delete_supported=false` with an explicit reason.

`DELETE /admin/dialogue-lab/memory-workspace/atom/{record_id}` requires admin authorization, the exact confirmation phrase, a current `expected_record_hash`, and an optional bounded reason. Stale or already inactive atoms return a safe `409`; rejected confirmation returns a safe `400`. Neither request bodies nor rejected values are returned.

## Revision and Audit

A successful delete creates a revision with the before/after safe snapshots, `valid_to` field diff, before/after hash, and delete/soft-delete metadata. It also creates a `delete` success audit event with actor, scope, session, reason, and changed-field names. Rejected confirmation, stale hash, and repeated delete attempts create redacted rejected audit events.

## Clear Preview

`POST /admin/dialogue-lab/memory-workspace/clear-preview` is admin-only and accepts atom filter fields. It returns bounded safe atom samples and matched counts without modifying any record. `include_turns` and `include_training_examples` are accepted only for an explicit no-delete preview contract; their matched counts remain zero.

Range clear execution has no endpoint in D-5A. It remains disabled until D-5B frontend confirmation, audit review, and browser E2E coverage are complete.

## D-5B UI and Browser Validation

The Memory Workspace atom detail now loads delete schema before exposing the current hash, soft-delete state, exact `DELETE_MEMORY_RECORD` input, and optional reason. Submit remains disabled until the exact phrase is entered. Success refreshes the safe workspace projection, detail state, revisions, and audit history; the default active list no longer contains the soft-deleted atom. `409` conflict responses require explicit delete-schema reload and validation responses use safe summaries without echoing rejected values.

Timeline, relationship, turn, and training-example details visibly display the unsupported delete reason with disabled controls. The atom detail also exposes a non-mutating clear preview over its safe scope/session context, including bounded samples, count, backend reason, and `CLEAR_MEMORY_RANGE`. Clear execution is visibly disabled and has no browser request path.

Frontend-testable behavior is complete only after a real-browser Playwright run. The D-5B suite covers delete schema/hash/phrase gating, soft-delete visibility, revision/audit history, unsupported timeline and relationship views, clear preview with disabled execute, normal-user denial, secret redaction, and 390px overflow.

## Safety and Tests

No migration is required: `valid_to` is an existing active/inactive lifecycle field used by Memory repository queries. Delete schema/result/revision/audit use only safe projections and no raw credential or request-body echo. Focused tests cover admin-only access, service-token denial, schema capabilities, confirmation/hash validation, unsupported views, soft-delete visibility, revision/audit effects, and non-mutating clear previews.

## Not Implemented

There is no rollback UI, physical deletion, bulk deletion, range-clear execution, or mutation of timeline, relationship, turn, or training records.