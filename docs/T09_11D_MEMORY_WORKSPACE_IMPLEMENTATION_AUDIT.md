# T09-11D Memory Workspace Implementation Audit

## Existing Foundation

Memory is already database-backed: `memory_atoms` stores typed, versioned atoms with scope, subject, persona, session, source, confirmation, validity, and supersession fields. `memory_links` stores typed atom relationships. `sessions` and `messages` are the raw-turn source and use authenticated `owner_user_id`; `interaction_traces` provides trace lineage. `behavior_examples` and `training_candidates` are the existing training-related sources. Character scope bindings provide a safe card-to-scope filter adapter.

The existing `MemoryService` and repository already support atom retrieval by scope, subject, persona, session, semantic type, and substring search. Admin projections use truncated previews. T09-11D-1 reuses these records as a read-only workspace adapter; it does not use legacy JSON/JSONL as primary storage and requires no migration.

## Projection Decision

`GET /admin/dialogue-lab/memory-workspace` is admin-only and returns stable empty lists plus safe summaries for atoms, derived timeline events, links, truncated session turns, and behavior-example/training-candidate records. Timeline is explicitly derived from existing atom timestamps; there is no independent event table yet. Raw trace payloads, system prompts, full provider responses, credentials, and tokens are not projected.

The cloud readonly audit file was not present in this workspace, so this audit uses the supplied legacy capability reference and verified current code only. Legacy atom/list/filter/export semantics map directly; timeline, relationship graph, raw turns, training records, revision history, and all mutation UX require staged redesign around ownership, confirmation, and audit.

## Deferred Risk

No PATCH, DELETE, range clear, bulk delete, or manual training-example write route exists in D-1. D-4 owns typed JSON edit with revisions/audit; D-5 owns confirmed delete/clear. T09/T10/T11 training pipeline integration remains read-only until its provenance and approval policy is defined.