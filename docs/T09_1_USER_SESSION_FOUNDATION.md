# T09-1 User and Session Foundation

## Scope

T09-1 adds a local/test user identity, opaque user-token sessions, and authenticated Web-session ownership. It is implemented locally on `t09-productization`; no production deployment, migration application, Nginx change, Worker action, or provider/fallback change is part of this milestone.

## Data Model

Migration `20261002_0007_user_session_foundation` follows `20260925_0006` and adds:

- `users`: UUID identity, display name, optional unique username/email, auth type, active flag, and timestamps.
- `auth_sessions`: UUID record, user foreign key, SHA-256 token hash, expiry, revocation/last-used timestamps, optional user agent, and hashed client IP. Raw access tokens are never stored.
- `oauth_accounts`: UUID placeholder, user foreign key, provider, provider subject, optional display name, and unique `(provider, provider_subject)` identity. No OAuth flow is implemented.
- `sessions.owner_user_id`: nullable user foreign key for staged compatibility with legacy/internal session creation.
- `sessions.channel_user_key` and `sessions.title`: optional channel mapping/display metadata.

Existing `sessions.user_id` remains unchanged as legacy/external subject data. New Web sessions set it to the authenticated user UUID string for compatibility with existing ContextBuilder and Memory subject behavior.

## Token Strategy

`POST /auth/dev-login` is available only when `ENABLE_DEV_AUTH=true`. It creates or retrieves a local development user by username, issues a random opaque bearer token once, and persists only its SHA-256 digest. `AUTH_SESSION_TTL_SECONDS` controls expiry and defaults to 24 hours.

`GET /me` resolves the bearer token to an active user. `POST /auth/logout` revokes the current auth session. Revoked, expired, malformed, unknown, and inactive-user tokens return the existing FastAPI-style `401 Unauthorized` response with a Bearer challenge.

This is deliberately a development/local bootstrap, not password authentication or QQ OAuth. The production default leaves `ENABLE_DEV_AUTH=false`, so the dev-login route returns `404` unless explicitly enabled.

## Service and User Token Boundary

Existing `/api/*` endpoints retain their `SERVICE_TOKEN` middleware without contract changes. This includes Chat, Memory, Knowledge, Worker Registry, and inference-job endpoints. A user token has no record in the service-token validation path and is rejected by those routes.

User routes are separate and use `require_current_user`:

- `POST /auth/dev-login`
- `POST /auth/logout`
- `GET /me`
- `POST /user/sessions`
- `GET /user/sessions`
- `GET /user/sessions/{session_id}`
- `GET /user/sessions/{session_id}/messages`

A service token does not resolve through the user-session table and is rejected by user routes. This keeps browser credentials separate from Worker and internal service credentials.

## Session and Message Ownership

New user-session creation derives the owner from the authenticated token. The request cannot provide `owner_user_id`, `user_id`, or a channel user key. The API creates a `web` session with `owner_user_id` and `channel_user_key` set from the authenticated user.

Messages do not gain a direct `user_id` column in T09-1. Session ownership is the authorization authority: message listing first validates `sessions.owner_user_id`, then returns only messages for that session. This avoids redundant ownership data and correctly accommodates assistant messages, which have no human user owner.

Legacy/internal sessions can retain a null `owner_user_id`; they are not exposed through the user-session routes. Existing service-token Chat behavior continues to create and use its existing session representation.

## Tests

Focused user API coverage verifies:

- dev-login disabled and enabled behavior;
- raw token is not stored in `auth_sessions`;
- `/me` resolves a valid user token;
- revoked and expired tokens are rejected;
- service and user tokens cannot cross their API boundaries;
- user A can create/list/read a session and its messages;
- user B receives `404` for user A's session and message history;
- anonymous user-session access is rejected.

The PostgreSQL migration contract now expects revision `20261002_0007`, the three new tables, the new session columns, and downgrade back to `20260925_0006` without the ownership schema.

## Not Included

- QQ OAuth or any QQ bot change.
- Password login or a production identity provider.
- Web frontend pages.
- User-facing chat send/stream endpoints; T09-2 will reuse the existing ChatService rather than duplicate ContextBuilder behavior.
- Production deployment or production migration application.
- Changes to T08 provider selection, fallback, Worker, inference jobs, or latency diagnostics.