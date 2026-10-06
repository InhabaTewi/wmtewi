# T09-11D Memory Workspace Plan

| Substage | Scope | Safety gate |
| --- | --- | --- |
| D-1 | Design audit and read-only safe projection API | Admin-only, truncated previews, no migration unless later model gap is proven, no mutation |
| D-2 | Workspace UI for atoms, timeline, links, turns, and training examples | Implemented: explicit filters/refresh, summary, tabs, truncated detail panel, safe capability flags, no raw prompts or secrets |
| D-3 | Filter/search/pagination/sorting/export | Implemented: server-validated sort/page metadata, masked active chips, per-view selection, current/selected JSON export from safe projections |
| D-4A | Safe edit backend | Implemented atom-only PATCH with confirmation, record hash, redacted revision/audit, and no UI |
| D-4B | Safe edit UI | Implemented atom-only schema editor with confirmation, hash concurrency, reason, revisions, and audit |
| D-4C | Rollback | Planned only after edit semantics and audit review |
| D-5A | Delete / clear backend | Implemented atom-only soft delete with hash, confirmation, revision/audit, and non-mutating atom clear preview; clear execute disabled |
| D-5B | Delete / clear UI | Implemented atom-only confirmed soft-delete UI and preview-only clear UI; browser E2E passed, clear execution remains disabled |
| D-6 | E2E, redaction, regression, training handoff | Secret scan, admin denial, provenance and pipeline contracts |

D-1 does not add a complete memory schema: existing atoms, links, sessions/messages, traces, examples, and candidates are sufficient for the read-only foundation. Any future timeline or relationship-write table requires a separate migration decision and tests.