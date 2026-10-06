# T09-4 Admin Console Foundation

## Scope

T09-4 adds a local, read-only administrator view. It introduces a persisted administrator flag, user-token-only `/admin/*` APIs, and the `apps/web` admin dashboard. It does not change production deployment, Nginx, Workers, QQ, Chat orchestration, service-token routes, feedback, datasets, training, or any destructive management action.

## Authorization

Migration `20261002_0008_admin_console_foundation` adds `users.is_admin`, defaulting to `false`. Existing and newly created users are non-admin unless explicitly marked by the gated development flow.

`require_current_admin_user` first resolves the normal opaque user bearer session, then requires `is_admin=true`. The boundary is deliberately separate from service authentication:

- No bearer token: `401`.
- Normal user token: `403`.
- Admin user token: permitted.
- Service token: `401` on `/admin/*`; service identity is not an administrator.
- Existing `/api/*` service-token routes remain unchanged.

Development login accepts `{ "admin": true }` only because the entire `POST /auth/dev-login` endpoint remains unavailable unless `ENABLE_DEV_AUTH=true`. Production defaults to `ENABLE_DEV_AUTH=false`. This is local development bootstrap only, not a password or OAuth privilege-escalation mechanism.

## Read-only APIs

All routes require an administrator user token:

- `GET /admin/overview`: readiness summary, provider mode, counts, Worker status counts, and inference queue status counts.
- `GET /admin/workers`: Worker identity, reported/effective status, capabilities, model name, and last-seen timestamps.
- `GET /admin/provider`: selected mode, readiness state, cloud/local/fallback booleans.
- `GET /admin/knowledge`: newest 20 document metadata, chunk counts, and bounded previews.
- `GET /admin/memory`: newest 20 memory metadata and bounded previews.
- `GET /admin/persona`: newest 20 Persona identifiers, names, versions, activation state, and timestamps.
- `GET /admin/sessions`: newest 20 session summaries, owner display name, message count, and bounded last-message preview.
- `GET /admin/traces`: newest 20 provider/fallback/runtime/timing summaries.

There are no mutation routes in this milestone. The console cannot delete Knowledge/Memory, edit Persona, alter users, control Workers, or manipulate inference jobs.

## Redaction

Admin responses are projection DTOs rather than model serialization:

- Provider responses omit base URLs, API keys, service tokens, database URLs, and all configuration secrets.
- Persona responses omit the full system prompt and metadata.
- Trace responses omit the raw payload, generated response, prompt/messages, Memory IDs/content, Knowledge IDs/content, and other context. Only a fixed timing-key allowlist and safe provider/fallback fields are returned.
- Knowledge, Memory, and session text use whitespace-normalized previews capped at 160 characters.
- Worker responses omit all credentials and internal request payloads.

## Web Console

`apps/web` shows the **管理员开发登录** option on the local login view. A user with `is_admin=true` receives a **管理后台** navigation entry. The read-only dashboard presents overview counts, readiness, Provider, Workers, Knowledge, Memory, Persona, recent sessions, and recent traces. Non-admin users never receive the navigation entry; a direct API attempt remains forbidden by the backend.

The existing Vite proxy now also forwards `/admin` to `http://localhost:8000` when `VITE_API_BASE_URL` is not set. Browser tokens remain user tokens only; the application never handles a service token.

## Local Development

Start Core and Web as documented in [T09_3_WEB_FRONTEND.md](T09_3_WEB_FRONTEND.md), setting `ENABLE_DEV_AUTH=true` for local Core. In the Web login screen, enter a development username, check **管理员开发登录**, then open **管理后台**.

## Validation and Limits

Focused backend tests cover admin authentication, disabled dev login, safe overview/provider data, resource read access, and trace/persona redaction. Frontend tests cover bearer attachment/forbidden handling and dashboard rendering with safe mocked data. Browser E2E against local Core uses only local/test infrastructure.

Deferred work:

- Production identity provider and real admin assignment workflow.
- Editable admin operations with explicit audit/confirmation policy.
- Trace feedback, datasets, training, QQ OAuth, QQ adapter, and streaming.
- Pagination, filtering, and detailed administration screens.