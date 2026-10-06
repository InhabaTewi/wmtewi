# T09-6 Dev Composition and E2E Tests

## Scope

T09-6 supplies a local/test composition for Core, Web, administrator views, and QQ webhook fixtures. It uses an isolated SQLite file, development authentication, a dummy QQ channel secret, deterministic chat output, and a Vite proxy. It never contacts an external LLM, starts a Worker, logs in to QQ/NapCat, changes Nginx, applies migrations to production, or uses a production database.

## Safe Environment Template

Use [.env.dev.example](../.env.dev.example) only as a local value reference. It contains no usable credential:

- `APP_ENV=test`
- `ENABLE_DEV_AUTH=true`
- `QQ_CHANNEL_TOKEN=dev-qq-channel-token`
- `DATABASE_URL=sqlite:///./.local/inaba-t09-dev.db`
- `VITE_API_BASE_URL=` so Vite uses its same-origin proxy

Do not commit a copied `.env`, `.env.worker`, real provider/service/channel token, database URL, logs, reports, browser artifacts, or screenshots.

## Local Composition

Open two PowerShell terminals at the repository root.

```powershell
.\scripts\dev_backend.ps1
```

The backend script sets process-only test values, creates `.local/inaba-t09-dev.db`, installs a local active Persona, and starts `scripts/local_e2e/run_t09_backend.py` at `127.0.0.1:8000`. The runner overrides only the FastAPI router and Knowledge dependencies with a fixed `T09 deterministic assistant reply.` and `HashEmbeddingProvider`; production provider/fallback code is not changed.

```powershell
.\scripts\dev_web.ps1
```

The Web script starts Vite at `http://127.0.0.1:5173` and proxies `/auth`, `/me`, `/user`, and `/admin` to local Core. To use a different backend port, pass `-BackendPort`; the script sets `VITE_API_PROXY_TARGET` only for that process.

## Tests

Run the deterministic cross-layer backend smoke and existing T09 focused coverage:

```powershell
.\scripts\test_t09.ps1
```

It covers development login, owner-scoped chat/history, admin overview authorization, QQ private reply, QQ duplicate-event replay, and QQ group-per-user mapping. It then runs frontend lint, TypeScript, and Vitest.

With both local servers already running, install Playwright once and run Chromium smoke tests:

```powershell
Set-Location apps\web
npm install
npx playwright install chromium
npm run e2e
```

The tests cover Web development login, new session/chat/reload history, administrator dashboard sections, and the absence of the admin navigation entry for an ordinary user. `playwright-report/` and `test-results/` are ignored generated output.

## QQ Fixture

The fixture sends a OneBot v11-shaped HTTP event; it does not open a QQ or NapCat connection:

```powershell
.\scripts\send_qq_fixture.ps1
.\scripts\send_qq_fixture.ps1 -Group
```

It uses `Authorization: Bearer dev-qq-channel-token`, returns the Core reply JSON, and can be repeated to observe event deduplication. Use a different local port with `-Port`; do not pass a real QQ token to a shared shell history.

## Limits

- The deterministic runner is for local/test composition only; deployment uses the normal configured provider router.
- SQLite `Base.metadata.create_all()` is intentionally a convenience for this local harness, not a substitute for Alembic production migrations.
- E2E contains no real outbound QQ `send_msg` behavior, media, group policy, QQ OAuth, or production secret configuration.
- Dedicated PostgreSQL migration integration tests still require `POSTGRES_INTEGRATION_URL` pointing at a disposable test database.