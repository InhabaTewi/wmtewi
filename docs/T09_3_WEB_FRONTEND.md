# T09-3 Web Frontend Foundation

## Scope

T09-3 adds the first local browser interface at `apps/web`. It consumes the user-token APIs introduced in T09-1 and T09-2; it does not modify backend Chat orchestration, database schema, CORS policy, production deployment, Nginx, Workers, QQ, administration, or feedback/trace APIs.

## Stack

- Vite
- React 19
- TypeScript
- Native CSS
- Vitest for the API-client unit tests

No UI framework or frontend state-management package is used. Browser state is React hook state. The opaque user bearer token is kept in `localStorage` under `inaba.web.access_token` for this development-only milestone. It is never logged or displayed by the UI.

## Local Development

Prerequisite: Node.js LTS and the Python project dependencies must be installed.

Start the API in a terminal with development authentication enabled:

```powershell
$env:ENABLE_DEV_AUTH = "true"
.\.venv\Scripts\python.exe -m uvicorn apps.control_api.main:app --reload
```

Start the Web frontend in a second terminal:

```powershell
Set-Location apps\web
npm install
npm run dev
```

Open the local Vite URL shown by the dev server, normally `http://localhost:5173`. Enter a valid development username and use **开发登录**. The API must be running with `ENABLE_DEV_AUTH=true`; the default backend configuration leaves that route disabled.

## API Base URL and Proxy

`VITE_API_BASE_URL` optionally specifies an API origin or prefix. Example:

```powershell
$env:VITE_API_BASE_URL = "http://localhost:18080"
npm run dev
```

When unset, requests use relative paths. Vite development proxy forwards `/auth`, `/me`, and `/user` to `http://localhost:8000`. This avoids a backend CORS change for local development. The frontend does not proxy or call service-token `/api/*` routes.

## Available Flow

1. Development login obtains an opaque user token and loads `GET /me`.
2. The left panel lists only the current user's sessions and creates new sessions.
3. Selecting a session loads chronological message history.
4. The composer sends non-streaming messages and appends the one persisted user/assistant pair returned by the API.
5. Logout calls the user-token logout API when possible and always clears local state.

The UI clears local authentication after a `401`. Ownership errors (`403`/`404`) show a safe error message and refresh the session list. Server errors show only the API error summary; network failures show a generic connection error.

## Validation

```powershell
Set-Location apps\web
npm run lint
npm run typecheck
npm run test
npm run build
```

Vitest tests the client request boundary: bearer auth on user requests, development login without bearer auth, 401 cleanup callback, and safe network failure mapping. Browser E2E against a real local Core is deferred to T09-6.

## Current Limits

- Development login only; no password or QQ OAuth.
- Non-streaming HTTP only; no SSE or WebSocket support.
- No administration, Worker, provider, Knowledge, Memory, or trace/feedback UI.
- No QQ adapter or bot integration.
- No production deployment configuration or production browser-token policy.

T09-4 can add an explicit administrator console and authorization model. T09-5 can add a QQ adapter that reuses the same user/session/ChatService boundary.