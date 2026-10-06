# T09-11E Dialogue Debug Implementation Audit

## Verified Reuse Path

- `ChatService` remains the only send orchestrator. It builds context through `ContextBuilder`, calls `ProviderRouter`, persists paired messages and `InteractionTrace`, and writes memory candidates through `MemoryService`.
- `ContextBuilder` holds raw persona prompts, history, memory, and knowledge only in process. E-1 adds a request-local observer that receives a count/hash-only projection; raw content is neither added to traces nor audit data.
- `InteractionTrace` already stores provider/model/timing metadata. It does not store the raw request, so E-1 does not claim raw payload recovery.
- Existing `SessionRecord` has no debug scope or card fields. `dialogue_debug_sessions` therefore adds an owner-bound metadata record rather than changing ordinary web/QQ session semantics.

## Security Decisions

- Every debug endpoint requires an authenticated admin user. Missing and service credentials remain unauthorized; normal users remain forbidden.
- Debug sessions are filtered by their creating admin. A second admin receives not-found for a different admin's debug identifier.
- Card selection is validated and recorded as session scope metadata. It does not modify the global `web-debug` binding or shared runtime config.
- Clear requires the exact `CLEAR_DEBUG_SESSION` literal and deletes only messages in that debug session. A redacted audit event is retained.
- Provider/model overrides are allowed only for cloud `ExternalOpenAIProvider`, only for one send, and only where the active provider profile explicitly permits the requested model. The shared Router and its provider model remain unchanged.
- Raw-debug output is an in-memory projection of section counts, roles, lengths, and truncated SHA-256 hashes. It excludes raw prompt/message content, keys, tokens, authorization, URLs, and database values. Audit records contain only booleans and identifiers.

## Deferred

- Debug UI and browser E2E are E-2.
- Full prompt/raw provider request retrieval remains disabled.
- Local-worker and fallback runtime overrides remain rejected until they have a request-scoped provider contract.