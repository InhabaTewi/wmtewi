# T09-11F-2 Search Console UI

## Scope

The admin-only Search Console consumes the F-1 deterministic mock Search Gateway. It provides a bounded query form, the four supported modes, cache toggle, evidence list/detail, cache view, read-only source/task views, and a non-mutating run-due dry-run.

## Safety

The UI renders only F-1 safe projections: query previews, masked URLs, hashes, bounded snippets, source names, timestamps, and scores. Rejected queries are cleared from UI state and replaced by a generic safe error. External network is disabled; no provider key, token, authorization header, database URL, unmasked URL query string, or raw document body is displayed.

## Validation

Playwright validates the administrator query/evidence/cache/source/task/dry-run workflow, ordinary-user denial, redaction, and 390px layout. Frontend-testable features are complete only after browser E2E / Playwright validation.

## Deferred

F-3 adds source/task editing, F-4 adds external adapters with secret references, and F-5 adds Dialogue Debug evidence preview integration.