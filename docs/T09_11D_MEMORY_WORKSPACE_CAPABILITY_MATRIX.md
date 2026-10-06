# T09-11D Memory Workspace Capability Matrix

| Capability | Legacy behavior | New target behavior | Data model | API/UI | Permission / redaction | Destructive / audit | Target / test |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Memory Atom list/detail/search/filter | Browse JSON assets | Safe paged atom projections | `memory_atoms` | D-1 API, D-2 UI | Admin, truncated content | No / read audit later | D-1 API tests |
| Memory Atom export / JSON edit / delete | Export and mutate JSON | Safe export; typed revisioned mutations | atoms + future revisions | D-3 / D-4 / D-5 | Admin, redacted | Edit/delete yes, audit required | Export/edit/delete tests |
| Timeline list/detail/edit/delete | Browse timeline files | Derived timeline then explicit event model if justified | atom timestamps, future table | D-1 / D-2 / D-4/D-5 | Admin, previews | Edit/delete deferred | Projection/mutation tests |
| Relationship graph/list/edit/delete | Relationship JSON | Link projections and future typed graph mutations | `memory_links` | D-1 / D-2 / D-4/D-5 | Admin, IDs only | Edit/delete deferred | Link/authorization tests |
| Raw dialogue turns list/detail/export/edit/delete | Read session JSONL | Owned message previews and export | `sessions`, `messages` | D-1/D-3; mutations deferred | Admin, truncated, no prompts | Edit/delete deferred | Owner/redaction tests |
| Training examples list/detail/export/edit/delete | Browse training files | Safe behavior/candidate projection and approved pipeline handoff | examples/candidates/traces | D-1/D-3; writes T10/T11 | Admin, truncated | Writes deferred | Provenance/redaction tests |
| Workspace filters | Scope/card/session/user/type keyword | Typed filters, pagination, sorting | existing indexes | D-1 API, D-3 UI | Admin | No | Filter tests |
| Current/selected export | Download view/selection | Explicit safe export only | projections | D-3 | Admin, redacted | No / audit export later | Export tests |
| Range clear / include turns / include training | Bulk clear switches | Confirmed scoped action design only | future action/audit records | D-5 | Admin, strict scopes | Yes / audit required | Confirmation tests |
| Audit log / redaction / permission | Implicit local files | Revision/action audit, safe previews, admin dependency | revisions + existing auth | D-4/D-5 | Admin-only | Required | Auth/secret scans |
| T10/T11 training integration | File-based datasets | Approved candidate and dataset lineage handoff | candidates/snapshots/jobs/runs | T10/T11 | Admin/provenance policy | Audited | Pipeline tests |

All list/detail/filter/export views require admin authorization. `edit`, `delete`, and `clear` are false in D-1; sorting, selected export, range clear, include-turns, and include-training controls are staged rather than implied by the read-only endpoint.

## Complete D-1 Governance Matrix

| Capability | Legacy behavior | New target behavior | Data model | API | UI | Permission | Redaction | Destructive? | Audit required? | Target substage | Test requirement |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Memory Atom list | Browse atoms | Safe list | atoms | D-1 | D-2 | Admin | Preview | No | Later | D-1 | Empty/seed |
| Memory Atom detail | Inspect JSON | Safe detail projection | atoms | D-1 | D-2 | Admin | Preview | No | Later | D-2 | Redaction |
| Memory Atom search/filter | Text filters | Typed query filters | atoms | D-1 | D-3 | Admin | Preview | No | No | D-1 | Keyword/type |
| Memory Atom export | Download JSON | Safe export | atoms | D-3 | D-3 | Admin | Preview | No | Export audit | D-3 | Export |
| Memory Atom JSON edit | Edit JSON | Typed revision edit | atoms/revisions | D-4 | D-4 | Admin | Strict | No | Yes | D-4 | Revision |
| Memory Atom delete | Delete item | Confirmed deletion | atoms/audit | D-5 | D-5 | Admin | N/A | Yes | Yes | D-5 | Confirm |
| Timeline list/detail | Timeline files | Derived read projection | atoms | D-1 | D-2 | Admin | Preview | No | Later | D-1 | Stable shape |
| Timeline edit/delete | Mutate events | Explicit event model first | future | D-4/D-5 | D-4/D-5 | Admin | Strict | Yes | Yes | D-4/D-5 | Mutation |
| Relationship graph/list | Link graph | Read links | links | D-1 | D-2 | Admin | IDs | No | Later | D-1 | Link filter |
| Relationship edit/delete | Edit edges | Confirmed typed link mutation | links/audit | D-4/D-5 | D-4/D-5 | Admin | N/A | Yes | Yes | D-4/D-5 | Confirm |
| Raw dialogue turns list/detail/export | JSONL turns | Truncated messages/export | sessions/messages | D-1/D-3 | D-2/D-3 | Admin | Preview | No | Export audit | D-1/D-3 | Owner/redaction |
| Raw dialogue turns edit/delete | Edit turns | No write policy yet | messages | Deferred | Deferred | Admin | Strict | Yes | Yes | Future | Policy |
| Training examples list/detail/export | Training files | Safe examples/candidates | examples/candidates | D-1/D-3 | D-2/D-3 | Admin | Preview | No | Export audit | D-1/D-3 | Provenance |
| Training examples edit/delete | Mutate examples | T10/T11 pipeline only | future | Deferred | Deferred | Admin | Strict | Yes | Yes | T10/T11 | Pipeline |
| Workspace filters | View switches | Scope/card/session/user filters | existing indexes | D-1 | D-3 | Admin | IDs | No | No | D-1 | Filters |
| Semantic type filters | Type select | Atom type filter | atoms | D-1 | D-3 | Admin | Preview | No | No | D-1 | Type |
| Keyword search | Free text | Substring search | atoms/messages | D-1 | D-3 | Admin | Preview | No | No | D-1 | Keyword |
| Pagination / sorting | Page lists | Bounded page, staged sorting | projections | D-1/D-3 | D-3 | Admin | Preview | No | No | D-1/D-3 | Bounds |
| Current / selected export | Export view/selection | Explicit safe exports | projections | D-3 | D-3 | Admin | Preview | No | Yes | D-3 | Export |
| Range clear | Clear range | Scoped confirm action | future audit | D-5 | D-5 | Admin | N/A | Yes | Yes | D-5 | Confirm |
| Include turns/training | Toggle data classes | Safe optional export | projections | D-3 | D-3 | Admin | Preview | No | Yes | D-3 | Export scope |
| Audit log | Local history | Revision/action audit | future audit | D-4/D-5 | D-6 | Admin | Redacted | No | Yes | D-4/D-6 | Audit |
| Redaction | Sanitized files | Central safe previews | DTOs | D-1 | D-2 | Admin | Required | No | No | D-1 | Secret scan |
| Permission enforcement | Local access | Admin dependency | auth sessions | D-1 | D-2 | Admin | Required | No | Yes | D-1 | 401/403 |
| T10/T11 training integration | Dataset files | Approved lineage handoff | candidates/snapshots/jobs | T10/T11 | T10/T11 | Admin | Provenance | No | Yes | T10/T11 | Handoff |