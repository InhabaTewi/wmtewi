# T09-2 Web Chat API

## Scope

T09-2 adds the authenticated, non-streaming Web chat send API. It reuses the existing `ChatService`, `ContextBuilder`, Memory, Knowledge, Persona, ProviderRouter, and provider fallback behavior. No frontend, QQ integration, production deployment, Worker action, migration application, or T07 feedback work is included.

## Endpoint

`POST /user/sessions/{session_id}/messages` requires a user bearer token issued by the gated development login flow.

Request:

```json
{
  "content": "Hello, Inaba.",
  "metadata": {
    "client": "web"
  }
}
```

`content` is trimmed, must not be blank, and is limited to 8,000 characters. `metadata` is passed through the existing Chat request metadata field.

Successful response:

```json
{
  "session_id": "session-id",
  "user_message": {
    "id": "message-id",
    "role": "user",
    "content": "Hello, Inaba.",
    "trace_id": "trace-id",
    "created_at": "2026-10-02T00:00:00Z"
  },
  "assistant_message": {
    "id": "message-id",
    "role": "assistant",
    "content": "...",
    "trace_id": "trace-id",
    "created_at": "2026-10-02T00:00:00Z"
  },
  "trace_id": "trace-id",
  "provider": "safe-provider-name",
  "runtime_mode": "api"
}
```

The response intentionally excludes system prompts, provider credentials, raw Memory/Knowledge context, and provider internals. `trace_id` is returned as a safe future feedback correlation value; this milestone adds no feedback API.

## Ownership and Persistence

The endpoint first verifies `sessions.owner_user_id` against the authenticated user. Missing sessions and sessions owned by another user both return `404`. Anonymous and service-token-only requests return `401` because only an active user auth session can satisfy the user-token dependency.

On success, existing `ChatService` behavior persists exactly one user message, one assistant message, and one interaction trace for the request. T09-2 then updates `sessions.updated_at`; a previously untitled session receives the first user message normalized to a maximum of 40 characters. Existing titles are preserved.

`GET /user/sessions/{session_id}/messages` remains owner-scoped and returns chronological message history with message ID, role, content, trace ID, and creation time. `GET /user/sessions` continues to return only the current user's sessions. This milestone does not add message count or preview fields, avoiding extra query complexity before frontend requirements are known.

## Service Boundary

User routes use the T09-1 user-token dependency. Existing `/api/*` Chat, Worker Registry, inference-job, Memory, and Knowledge endpoints retain service-token authentication and contract compatibility. A user token cannot access service-only endpoints, and a service token cannot access the user chat route.

## Streaming and Migration

The API is non-streaming HTTP in T09-2. SSE or WebSocket streaming is reserved for T09-3 or a later frontend-focused milestone; provider behavior is not refactored for streaming here.

Migration: **No**. T09-1 revision `20261002_0007_user_session_foundation` already supplied `owner_user_id`, `title`, and `updated_at` on the real `sessions` table.

## Tests

Focused deterministic-provider tests cover successful send/reply, paired message and trace persistence, title and timestamp updates, ordered history, anonymous/service-token/user-B denial, missing sessions, blank content, and oversized content. Existing T09-1 auth/session tests and internal Chat/provider tests remain regression coverage.