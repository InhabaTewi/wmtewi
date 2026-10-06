# T09-11D-3 Memory Workspace Filter Export

## Read-only Retrieval

D-3 keeps the admin-only `GET /admin/dialogue-lab/memory-workspace` contract. It supports the D-2 filters plus `view`, `page_size`, `page`, `sort_by`, and `sort_order`. Sort fields are validated against a per-view whitelist. The response includes each view's total, page, and page size; all records remain D-1 safe projections with bounded previews.

The UI applies filters explicitly, shows removable active chips, and masks card, session, and user identifiers. Only view, sort, and page-size are restored through the URL; keyword and identifiers remain local state. Each view maintains a separate selection set.

## Safe Export

Current-view and selected-record actions download browser JSON without a second raw-data request. Every payload contains export type, view, generated timestamp, current filters, sort, page metadata, count, `redacted: true`, `safe_projection: true`, and only the already-projected records. Export filenames contain only the view name. System prompts, provider keys, tokens, authorization values, database URLs, and untruncated message content are unavailable.

## Boundaries and Tests

Vitest covers sort whitelisting, masked chips, safe export metadata, preview truncation, and atom versus unsupported edit rendering. Playwright covers admin access, filters/chips, sorting, page size, selection, download metadata, atom schema edit confirmation and audit/revision views, destructive-action disablement, ordinary-user denial, and 390px layout. D-4A provides atom-only backend editing with redacted revision/audit records; D-4B provides its UI. D-5 owns delete/clear confirmation and audit.