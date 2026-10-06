# T09-11D-2 Memory Workspace UI

## Read-only Structure

Memory Workspace is a single admin-only Dialogue Lab panel. It uses the D-1 typed projection and does not cache response content in browser storage. The filter area supports scope, card, session, user, semantic type, role, source, keyword, and bounded limit. Apply, reset, and refresh are explicit actions so keyword input never requests on every keystroke.

Summary metrics show atom, timeline, relationship, turn, and training-example counts. Tabs provide Memory Atoms, Timeline, Relationships, Raw Turns, and Training Examples. Each record uses the server-provided safe preview and applies a second client truncation guard. The detail panel exposes only projected fields and limits values to a controlled preview length.

## Safety and Staging

Capability flags remain visible. Export current view, Edit JSON, Delete item, Clear range, and Bulk delete are disabled with the reason that later stages require administrator confirmation, audit logs, and regression coverage. No raw system prompt, provider key, token, authorization value, or untruncated request/response content is rendered.

D-3 adds server-validated pagination and sort controls, masked active filter chips, per-view selection, and browser JSON export for the current page or selected records. URL restoration stores only view/sort/page-size state; identifier and keyword values remain local. Exports include redaction metadata and reuse only the API's safe projection. D-4B adds an atom-only schema editor with confirmation, hash concurrency, reason, revisions, and audit; unsupported views retain an explicit disabled reason. D-5B adds atom-only delete schema/confirmation/hash/reason controls, refreshed delete revision/audit history, and non-mutating clear preview with disabled clear execution. Frontend-testable features are complete only after real-browser Playwright validation. D-4C owns rollback.