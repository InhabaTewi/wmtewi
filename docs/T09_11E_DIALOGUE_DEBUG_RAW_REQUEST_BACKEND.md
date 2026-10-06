# T09-11E-1 Dialogue Debug / Raw Request Backend

## Admin API

- `POST /admin/dialogue-lab/debug-sessions`: create an admin-owned debug session with `scope` and optional validated `card_id`.
- `GET /admin/dialogue-lab/debug-sessions`: list only the caller's debug sessions.
- `GET /admin/dialogue-lab/debug-sessions/{id}`: safe detail containing message role/hash/length summaries and redacted audit events.
- `POST /admin/dialogue-lab/debug-sessions/{id}/switch-card`: validate and replace only that session's selected card metadata.
- `POST /admin/dialogue-lab/debug-sessions/{id}/clear`: requires `{ "confirm": "CLEAR_DEBUG_SESSION" }` and audits the deletion.
- `POST /admin/dialogue-lab/debug-sessions/{id}/messages`: sends through `ChatService`; returns assistant text, final provider/model, runtime, timing, trace ID, and optional redacted projection.

## Request Safety

`raw_debug=false` returns `debug_payload_available=false` and no payload. With `raw_debug=true`, the server returns only context counts, model-message roles, content lengths, and short hashes. It never returns raw prompt, message content, memory/knowledge text, provider key, token, authorization, database URL, or raw model request.

## One-Send Override

`provider_override="external-openai"` with `model_override` is valid only for the cloud external provider and a model in the active profile's configured catalog/default. The service clones the provider only for that request and keeps the original `ProviderRouter` and provider `model_id` unchanged. Unsupported runtime/provider/model combinations return a safe conflict response.

## Persistence

Migration `20261003_0014` adds `dialogue_debug_sessions` and `dialogue_debug_audit_events`. Normal session/message/trace tables remain the source of chat persistence. Audit metadata is redacted before write.

## Validation

Focused tests cover admin/service/user boundaries, owner isolation, explicit clear and audit, deterministic send/timing/trace summaries, raw-summary redaction, rejected overrides, and a real one-send approved model override using an in-memory HTTP transport.

## E-2 Frontend

The admin-only Dialogue Debug UI implements debug-session list/create/detail, card switch, phrase-gated clear, and ChatService-backed send controls. It supports permitted send-time provider/model overrides, context summary, collapsed raw-debug summary, trace, and timing projections. The raw-debug UI is redacted only: it renders count/hash/length/role summaries and never raw prompts, full system prompts, provider keys, or full memory/knowledge text. Frontend-testable features are complete only after browser E2E / Playwright validation.