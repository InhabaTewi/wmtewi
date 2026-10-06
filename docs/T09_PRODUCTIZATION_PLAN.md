# T09 Productization Plan

## Background and Baseline

T08-7 latency hardening is the productization baseline. `t09-productization` descends from the final-acceptance tag `t08-7-latency-hardening` at `a73b17d498a562e5097e6d9811d943ea2b912bb7`. Production remains active on Core port `1515` with `localhost/inaba-core:6526779`, rollback on `1516` with `localhost/inaba-core:277fda1`, Nginx `/tewi -> 1515`, database revision `20260925_0006`, and an empty inference queue at the start of T09 planning.

T09 turns the existing backend capability into a user-accessible, manageable product while preserving the Core as the authority for Persona, Memory, Knowledge, provider routing, Worker Registry, and trace persistence. T09-0 makes no production or application change.

## Current Capability and Gap

The Core persists sessions/messages, retrieves persona-scoped memory and knowledge, and writes trace payloads. It can route inference to cloud or a local Worker with fallback. All `/api/*` endpoints are protected by one `SERVICE_TOKEN`, however, and Chat trusts request-supplied `user_id` and `session_id`. Consequently, a Web browser cannot safely use the current API as a user-facing interface.

The immediate gap is product identity and ownership, not chat inference. There is no users table, login state, user token, owner foreign key, session listing/message history API, frontend, admin UI, or QQ adapter in this monorepo.

## Milestones

### T09-1 User and Session Foundation (implemented locally, not deployed)

- Added `users`, `auth_sessions`, and OAuth-account placeholder tables through forward-only revision `20261002_0007`.
- Added gated local development login, opaque hashed-token sessions, `/me`, and logout.
- Added authenticated Web session creation/listing/read/history routes using `sessions.owner_user_id`.
- Preserved existing service-token/internal routes, including Worker and inference-job APIs.
- Added focused user-token, ownership, and migration-contract regression coverage.

### T09-2 Web Chat API (implemented locally, not deployed)

- Added owner-scoped non-streaming `POST /user/sessions/{session_id}/messages`.
- Reused existing ChatService, ContextBuilder, Persona, Memory, Knowledge, and ProviderRouter without duplicating orchestration.
- Returns paired persisted user/assistant messages, safe trace ID, provider name, and runtime mode.
- Updates session timestamp and assigns an initial deterministic title without an LLM call.
- No migration was needed because T09-1 already added ownership, title, and timestamps.

### T09-3 Web Frontend (implemented locally, not deployed)

- Added `apps/web`, a Vite/React/TypeScript browser app with native CSS and Vitest API-client coverage.
- Added development login, current-user display, owner-scoped session list/create/select, chronological history, and non-streaming message send/reply display.
- Stores the opaque development user token only in localStorage; service tokens are never exposed to or used by the browser.
- Uses a Vite development proxy for user/auth routes, so Core CORS and production configuration remain unchanged.
- SSE/WebSocket streaming, administration, QQ, production deployment, and trace/feedback views remain deferred.

### T09-4 Administration (implemented locally, not deployed)

- Added `users.is_admin` in forward-only revision `20261002_0008_admin_console_foundation`; ordinary users remain non-admin by default.
- Added gated development admin login and admin-user-token-only read APIs for safe overview, Provider, Worker, Knowledge, Memory, Persona, session, and trace summaries.
- Added Web administration navigation and a read-only dashboard. Service tokens remain unable to access `/admin/*`.
- Projected all admin responses through redacted DTOs; no secret/config/provider credential, system prompt, raw trace context, or destructive operation is exposed.
- Worker registration, heartbeats, job claims, and job completion remain service-only. Feedback and all mutable management features remain deferred.

### T09-5 QQ Channel (implemented locally, not deployed)

- Added protected `POST /channels/qq/onebot/events` for OneBot v11-style private/group text events, authenticated only by a distinct `QQ_CHANNEL_TOKEN`.
- Maps QQ sender identity through `oauth_accounts(provider="qq")`, creates channel users without QQ token storage, and creates owner-scoped deterministic QQ sessions.
- Supports private and group-per-user sessions; group isolation uses `group:<group_id>:user:<user_id>`.
- Reuses `ChatService`, ContextBuilder, Memory, Knowledge, Persona, provider routing, paired messages, and traces without a separate bot orchestration path.
- Added `channel_events` in revision `20261002_0009_qq_channel_foundation` for unique event deduplication and replayed-reply responses.
- Supports text only. Outbound QQ `send_msg`, real NapCat/QQ connectivity, media, complex group policy, token configuration UI, and production deployment remain deferred.

### T09-6 Frontend and E2E Tests (implemented locally, not deployed)

- Added a Windows-first local composition: deterministic FastAPI Core with isolated SQLite and Hash embeddings, plus a Vite proxy launcher.
- Added a safe `.env.dev.example`, focused `test_t09_smoke.py`, T09 focused-test script, and HTTP QQ OneBot fixture sender using dummy configuration only.
- Added Playwright Chromium smoke coverage for Web login/chat/history reload, admin dashboard visibility, and ordinary-user admin navigation denial.
- The deterministic provider exists only as a dependency override in the local E2E runner; production router/fallback code remains unchanged.
- Real QQ/NapCat connectivity, production configuration, production database migration, Nginx, Worker startup, media, and outbound QQ delivery remain deferred.

### T09-12E-2B Production Auth and Admin Bootstrap (implemented locally, not deployed)

- Added isolated password credentials with salted PBKDF2-HMAC-SHA256 hashes, username/email password login, and the existing opaque hash-only browser session model.
- Added `python -m apps.control_api.cli auth bootstrap-admin`; it requires an interactive confirmation or a locally protected password file and never accepts a plaintext `--password` argument.
- Production builds render the password form only; the development-login form remains available solely to development builds and never stores a password in browser storage.
- Local Playwright validates password login, role boundaries, logout, safe failure, and 390px layout using test-only fixtures. No cloud account, production database row, migration, Nginx setting, or service-token bridge was created.

### T09-12E-3R Dialogue Debug FK Hotfix (implemented locally, not deployed)

- Fixed PostgreSQL write ordering for admin Dialogue Debug session creation by flushing its `SessionRecord` before inserting the dependent debug-session record.
- Added an opt-in dedicated-PostgreSQL endpoint regression; no migration or production data cleanup is required because the schema and foreign key are unchanged.
- Staging and approved browser reruns remain required before any production release.

### T09-7 Real QQ / NapCat Adapter Preparation (implemented locally, not deployed)

- Retained the protected OneBot callback and added optional outbound text delivery through `NoopQQOutboundSender` by default or a local `NapCatHttpQQOutboundSender` when explicitly enabled.
- Added outbound delivery state to `channel_events` in revision `20261002_0010_qq_outbound_status`, preserving assistant persistence when delivery fails and preventing duplicate sends on event replay.
- Supports only OneBot `send_private_msg` and `send_group_msg` with a bearer token header; response data and persisted errors exclude tokens and full endpoint configuration.
- Added dummy NapCat environment/fixture materials and mock-transport coverage. Real NapCat/QQ login, production configuration, deployment, media, and complex group policy remain deferred.

### T09-8 Local NapCat Manual Integration (runbook and local composition readiness implemented)

- Added an ignored private QQ configuration path for the local deterministic launcher. It permits only QQ callback/outbound settings and always retains test mode and a local SQLite database.
- The deterministic local composition now reports ready for its SQLite and hash-embedding substitutes; Core's normal PostgreSQL/pgvector readiness policy is unchanged.
- Added a safe manual runbook covering authenticated callback requirements, inbound/noop verification, one opt-in private reply, deduplication, group fixture-only coverage, and log/secret boundaries.
- A real NapCat callback and outbound reply remain operator-run local checks; no QQ credentials, account identifiers, event capture, or production resource is included in this repository.

### T09-9 Cloud QQ Channel Runtime Planning (templates only, not deployed)

- Defined Cloud Core as the persistent QQ Channel owner and Windows as development/testing plus optional RTX Worker only; Windows is not a production webhook or NapCat runtime.
- Recommended same-host/private-network NapCat and embedded Core as the first real deployment topology; documented a separate-host option requiring HTTPS, protected API networking, request limits, rate limiting, and allowlisting where possible.
- Added placeholder-only Podman, systemd, secret-variable, and Nginx templates. No cloud configuration, Nginx route, migration, QQ account, or token was applied.
- Added a preflight, dry-run, canary, monitoring, and rollback plan for a later Cloud deployment milestone.

### T09-11A Dialogue Lab Capability Parity Foundation (implemented locally, not deployed)

- Imported legacy Dialogue Lab capability semantics as a reference and added a capability-level parity matrix, best-of-both design, and staged implementation plan.
- Added admin-only, read-only Dialogue Lab capability/overview/resource projections with strict redaction and no mutation routes.
- Added a server capability registry and a new Web Dialogue Lab information architecture with explicit status, risk, stage, and disabled planned operations.
- Added a safe Debug Chat entry that reuses owner-scoped ChatService and exposes only provider/runtime/trace metadata; prompt/raw request/provider override remain deferred.

### T09-11B Character Card Persona CCv3 Management (implemented locally, not deployed)

- Added forward-only `20261003_0011` card, revision, and scope-binding persistence with admin-only CRUD, soft archive, publish, rollback, defaults, and masked group binding.
- Added CCv3 import/export with unknown extension passthrough, safe prompt summaries in normal projections, and an explicit admin-only export path.
- Added Dialogue Lab Character / Persona Library controls, typed browser API client, focused backend/frontend tests, and no production/QQ/runtime changes.

### T09-11C Shared Config and Provider Profiles (implemented locally, not deployed)

- Added forward-only shared-config, provider-profile, provider-config, and revision persistence with admin-only profile lifecycle and masked provider configuration projections.
- Added Shared Config, Provider Profile, Provider Config Card, Model Runtime Summary, memory runtime, AIRI saved-config, and resolved-config-preview UI. Resolver results visibly identify shared configuration and card override precedence.
- Raw API keys are neither persisted, returned, displayed, nor accepted as a browser input. Configuration supports `api_key_env` and masked `api_key_secret_ref` only; secret-value editing requires a future Secret Manager.
- Saved configuration is not a live runtime mutation path. Runtime, worker, QQ/NapCat, TTS, VRM, Live2D, memory-asset management, raw model request debug, send-time model overrides, and Search Gateway UI remain deferred to T09-11D through T09-11G.

### T09-11D-1 Memory Workspace Backend Foundation (implemented locally, not deployed)

- Added an admin-only read-only Memory Workspace projection over existing memory atoms/links, owned session messages, behavior examples, and training candidates; no migration or legacy JSON/JSONL primary store was introduced.
- Added safe filters, stable empty state, truncated previews, derived timeline entries, and disabled edit/delete/clear capability flags. Raw prompts, provider responses, credentials, and full user content remain unavailable.
- JSON edit, delete, range clear, bulk mutation, manual training writes, and export UI remain staged for T09-11D-3 through D-6 with confirmation, revision, and audit requirements.

### T09-11D-2 Memory Workspace Read-only UI (implemented locally, not deployed)

- Added a single admin-only Dialogue Lab Memory Workspace with explicit filters, summary statistics, atoms/timeline/relationships/raw-turns/training-example tabs, stable empty/error states, preview truncation, and a safe detail panel.
- Added visible capability flags and disabled export/edit/delete/clear/bulk-delete controls. No raw prompts, provider keys, credentials, token values, or unbounded message content are rendered.

### T09-11D-3 Memory Workspace Filtering / Pagination / Safe Export (implemented locally, not deployed)

- Added read-only server-validated pagination and sort metadata, masked active filter chips, per-view selection, and current/selected browser JSON exports.
- Export records are copied only from the D-1 safe projection and include `redacted: true` and `safe_projection: true`; identifier and keyword filter values are not written to URL state or export filenames.
- JSON edit, delete, range clear, and bulk delete remain disabled pending D-4/D-5 confirmation, audit, revision, and regression safeguards.

### T09-11D-4A Memory Workspace Safe Edit Backend (implemented locally, not deployed)

- Added atom-only admin PATCH behind the exact `EDIT_MEMORY_RECORD` confirmation phrase and optimistic `expected_record_hash` concurrency check.
- Added redacted revision and audit persistence, safe schema/revision/audit reads, and validation errors that never echo rejected payload values.
- Timeline, relationships, raw turns, and training examples remain read-only; edit UI, rollback, delete, clear range, and bulk operations remain deferred.

### T09-11D-4B Memory Workspace Safe Edit UI (implemented locally, not deployed)

- Added an atom-only schema-driven admin editor with expected-hash concurrency, exact confirmation, optional reason, safe error summaries, revisions, and record-scoped audit events.
- The browser receives no full existing atom content; all non-atom memory views remain visibly read-only with an unsupported reason.
- Rollback, delete, clear range, and bulk actions remain deferred.

### T09-11D-5A Memory Workspace Delete / Clear Backend (implemented locally, not deployed)

- Added admin-only atom delete schema and confirmed soft delete using the existing `valid_to` lifecycle field, expected-hash concurrency, redacted revision, and audit records.
- Added atom-only non-mutating clear-range preview with bounded safe samples; timeline, relationship, turn, and training records remain immutable.
- Delete UI, clear execution, rollback, bulk deletion, and all browser E2E for deletion remain deferred to D-5B or later.

### T09-11E-1 Dialogue Debug / Raw Request Backend (implemented locally, not deployed)

- Added admin-owned, scope- and card-tagged debug sessions with safe detail summaries, explicit clear confirmation, and redacted audit events.
- Debug sends reuse `ChatService`, `ContextBuilder`, `ProviderRouter`, trace persistence, and memory-service handling. Returned raw-debug data is count/hash-only and request-local; raw prompt/request, keys, tokens, and URLs are neither persisted nor returned.
- Added a real one-send model override only for an active-profile-approved external cloud model. The shared router/provider configuration remains unchanged. Debug UI and browser E2E remain deferred to T09-11E-2.

### T09-11E-2 Dialogue Debug UI / Browser E2E (implemented locally, not deployed)

- Added the admin-only Dialogue Debug UI with debug-session list/create/detail, card switch, explicit confirmation-gated clear, and ChatService-backed debug send controls.
- Added permitted send-time provider/model override UI plus context summary, redacted-only raw-debug summary, trace, and timing views. It never displays raw prompts, full system prompts, provider keys, or full memory/knowledge text.
- Playwright validates administrator workflow, ordinary-user denial, redaction, and 390px layout. Frontend-testable features are complete only after browser E2E / Playwright validation.

### T09-11F-1 Search Gateway / Evidence Cache Backend Foundation (implemented locally, not deployed)

- Added separate cache, document, evidence, source, and crawl-task tables with an Alembic migration. These tables are not Knowledge documents or pgvector retrieval input.
- Added admin-only deterministic mock search modes, hash/preview-only cache records, safe evidence detail/list projections, read-only source/task views, and a non-mutating run-due dry-run. No provider adapter, external network request, worker, or crawl runs in this stage.
- External adapters, Search Console UI, browser E2E, source/task mutation, and Dialogue Debug evidence preview remain deferred. Frontend-testable features are complete only after browser E2E / Playwright validation.

### T09-11F-2 Search Console UI / Browser E2E (implemented locally, not deployed)

- Added the admin-only Search Console with bounded query/mode/cache controls, safe evidence list/detail, cache view, read-only source/task views, and a non-mutating run-due dry-run.
- The UI consumes only F-1 safe projections: masked URLs, query previews, hashes, bounded snippets, scores, and redacted task/source metadata. External network remains disabled.
- Playwright validates the administrator workflow, ordinary-user denial, redaction, and 390px layout. Frontend-testable features are complete only after browser E2E / Playwright validation.

### T09-12 Real Integration / Real Data / Real QQ Canary (acceptance plan only, not executed)

- Defines a controlled acceptance path for real Web/Dialogue Lab data and real QQ canaries using only test QQ accounts, test groups, dummy or canary tokens, minimal permissions, rollback-ready configuration, and cleanable test data.
- Mock E2E passed does not mean real acceptance passed. Real acceptance requires a controlled canary with a test QQ account plus browser and trace evidence.
- This stage does not start NapCat, perform QQ login, touch real data, modify cloud resources, expose a public webhook, or commit account data, QR images, tokens, logs, or chat content.
- While cloud public ingress remains HTTP-only, real QQ/NapCat traffic must use cloud localhost or internal-network HTTP to the Core QQ Channel endpoint. The future HTTPS webhook target is `https://wmtewi.space/tewi/channels/qq/onebot/events`.

### T09-11D-5B Memory Workspace Delete / Clear UI (implemented locally, not deployed)

- Added atom-only delete schema, hash, confirmation, reason, conflict-safe feedback, soft-delete refresh, and revision/audit history controls in the Memory Workspace detail panel.
- Added non-mutating atom clear preview with bounded safe samples and an explicitly disabled range-clear execute control; derived views retain disabled delete controls and reasons.
- Real Playwright browser coverage validates atom delete, clear preview, disabled clear execution, unsupported derived views, ordinary-user denial, safe rendering, and 390px layout. Rollback, clear execution, and bulk deletion remain deferred.

This order differs from the original specification only in making the Web API contract precede the frontend and QQ adapter. The repository has no existing browser or QQ implementation to preserve, while the current Core needs an ownership boundary before either channel can safely access it.

## T09-1 Minimum Implementation Plan

### Goals

T09-1 adds authenticated user identity and session ownership while preserving the existing service-token endpoints, Worker protocol, provider behavior, and current API smokes. It does not add QQ OAuth, deploy production changes, or implement a frontend.

### Candidate Data Model

Names below are candidates; existing table names are retained where present.

| Candidate | Intended fields | Decision rationale |
| --- | --- | --- |
| New `users` | UUID `id`, `display_name`, nullable unique `username` and/or email, `auth_type`, `is_active`, timestamps | Establishes the first durable authenticated identity |
| New `auth_identities` or `oauth_accounts` | UUID `id`, `user_id` FK, provider, provider subject, timestamps, unique provider/subject | Supports local identity now and QQ/OAuth identity later without putting provider IDs on `users` |
| New `auth_sessions` | UUID `id`, `user_id` FK, token hash only, expiry, revocation/last-used timestamps | Provides revocable browser/dev login state; never persist raw bearer tokens |
| Existing `sessions` | Add nullable `owner_user_id` FK, `channel_user_key`, optional title, timestamps already exist | `owner_user_id` is authoritative for Web access. Nullable supports a staged backfill and preserves existing channel/service sessions. Existing `user_id` remains a legacy/external subject field during transition. |
| Existing `messages` | Keep `session_id` FK as the ownership path; optionally add nullable `author_user_id` only if product audit requires actor-level attribution | Do not duplicate owner data prematurely. Session authorization controls message access; assistant messages do not have a human author. |

T09-1 should choose UUIDs for `users` and auth tables to align with existing entity IDs. It should add indexes for `sessions.owner_user_id` plus the list ordering path, and database constraints that prevent an auth session or identity from pointing to a missing user. The migration must be a new forward-only revision after `20260925_0006`; it is not applied to production in this task.

### Ownership and Channel Policy

For Web-originated sessions, derive the authenticated user from the token and set `sessions.owner_user_id`; never accept an owner ID from the browser request. A user may read or send messages only to sessions they own, unless an explicit future sharing policy exists.

`channel` remains the source channel (`web`, later `qq`, etc.). `channel_user_key` is a channel-scoped external identity for adapter mapping and is distinct from the authenticated Web owner. Existing `sessions.user_id` is preserved as legacy subject data until a tested migration/backfill policy is approved. Memory subject selection must be derived from the authenticated owner for Web paths, not supplied unchecked by the browser.

### Authentication Strategy

T09-1 should start with local development login, such as a development username flow issuing a short-lived user token or an opaque auth-session token. Password storage, external OAuth, and QQ OAuth are explicitly deferred.

Use separate dependencies and token namespaces:

- Service token: existing Core-to-Worker, deployment, CLI-adjacent, and internal/channel routes; behavior must remain compatible.
- User token: new browser-facing API routes only; resolves an active `users` row and never grants service/internal access.
- Administrator authorization: defer its role model until T09-4; no management endpoint becomes browser-public merely because user login exists.

The current blanket `/api/*` service-token middleware will require an implementation change in T09-1 so designated user routes can use the user-token dependency while existing routes retain service-token protection. That change must be covered by regressions proving service-only routes reject a user token and user routes reject a service token unless an intentional bridge is documented.

### Compatibility Strategy

- Preserve existing `/api/chat`, memory, knowledge, workers, and inference-job contracts for service callers during T09-1.
- Do not change ProviderRouter, readiness, local/cloud fallback, Worker behavior, or worker credentials.
- Do not retrofit user login into service-token automation.
- Do not expose raw trace payloads, provider errors, service credentials, or Worker claim endpoints to browsers.
- Make legacy sessions readable only through existing service APIs until an explicit ownership/backfill decision exists.

### Migration Strategy

1. Add a single or small coherent set of Alembic revisions after `20260925_0006`.
2. Test upgrade/downgrade/re-upgrade against a dedicated local PostgreSQL test database with pgvector.
3. Test SQLite behavior only if the application continues to claim SQLite unit-test support for the new constraints.
4. Do not apply the migration to production in T09-1 planning or implementation preparation.
5. Document an explicit production backfill/legacy-session policy before any deployment.

### Test Strategy

T09-1 minimum coverage:

- User model uniqueness/active-state tests.
- Authentication dependency tests for missing, invalid, expired, revoked, and valid user tokens.
- Regression tests for existing service-token authentication and Worker/inference endpoints.
- Session ownership tests: user A cannot list/read/send to user B sessions; browser body cannot select another owner.
- Chat session creation tests proving new Web flows populate `owner_user_id` and use the owner-derived memory subject.
- Existing ChatService, ContextBuilder, provider, Memory, Knowledge, readiness, and Worker tests.
- Dedicated PostgreSQL migration tests from `20260925_0006` to the new head.

## Risks

- A user-token feature added under the current catch-all `/api/*` service middleware could accidentally widen internal endpoints. Route grouping and explicit dependencies are required.
- The current free-form `sessions.user_id` is already used by Memory and channels. Replacing it abruptly would break existing behavior; use an additive transition.
- Browser history and trace visibility can expose sensitive content. Ownership, redaction, retention, and admin policy must precede trace browsing.
- The shared service token is appropriate for the existing Worker protocol but unsuitable for browsers. Never put it in frontend code or browser storage.
- QQ account identity and group/direct-message semantics need their own mapping rules; they should not be guessed from the Web schema.

## Non-Goals

- No production deployment, Nginx change, PostgreSQL production migration, or Worker startup in T09-0.
- No T07 trace/feedback implementation work.
- No QQ OAuth, QQ bot startup, or external bot reconfiguration in T09-1.
- No frontend project before user-facing API contract work.
- No alteration of `t08-7-latency-hardening` or deletion of T08 diagnostic evidence.

## Exit Criteria for T09-1

T09-1 is ready to hand off to T09-2 when a user can authenticate in local development, create a session that has authenticated ownership, access only their own session history, send chat through the existing Core orchestration path, and all existing service-token/Worker/provider regressions still pass. No production migration is implied by that local milestone.