# T09-11D-4A Memory Workspace Safe Edit Backend

## Contract

Only `atom` supports editing in D-4A. `GET /admin/dialogue-lab/memory-workspace/{view_type}/{record_id}/edit-schema` returns either an atom schema with a safe preview and record hash, or `edit_supported=false` for a derived/unsupported view. `PATCH /admin/dialogue-lab/memory-workspace/atom/{record_id}` requires admin authorization, `confirm: EDIT_MEMORY_RECORD`, an `expected_record_hash`, and a typed payload.

Allowed atom fields are `semantic_type`, `content`, `importance`, and `confidence`. Semantic type is allow-listed, content is bounded, numeric fields are in $[0,1]$, unknown fields are forbidden, and secret-like keys/values are rejected. A stale hash returns `409`.

## Revision and Audit

Every accepted edit creates a redacted revision with field names and before/after safe snapshots, and a success audit event. Rejected confirmation and stale edits create a rejected audit event. Revisions and audit reads remain admin-only and never return full request bodies, authorization headers, tokens, database URLs, or secret values.

## D-4B UI

The workspace detail panel now exposes a schema-driven editor only for atoms. It displays the current record hash, allowed fields, exact confirmation phrase, optional reason, revisions, and record-scoped audit events. The editor starts with safe metadata only and never receives existing untruncated atom content.

JSON must be a non-empty object containing only fields allowed by the backend schema. Saving stays disabled until the exact confirmation phrase is supplied. A successful save refreshes safe detail data, workspace data, schema, revision, and audit views; conflict errors require a schema reload. Timeline, relationship, raw-turn, and training-example views explicitly display an unsupported reason with disabled edit control.

## D-5A Delete / Clear Backend

D-5A adds atom-only soft delete through the existing `valid_to` lifecycle field, `DELETE_MEMORY_RECORD`, expected-hash concurrency, redacted revision/audit, and atom clear preview. D-5B adds the schema-driven atom delete UI, safe conflict/validation handling, revision/audit refresh, and preview-only clear UI validated in real Playwright browser tests. Timeline, relationships, raw turns, and training examples remain immutable. See `T09_11D_MEMORY_WORKSPACE_DELETE_CLEAR.md` for the contract.

Rollback, range-clear execution, and bulk actions are not implemented. D-4C may add rollback after review.