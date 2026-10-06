# T09-8 Local NapCat Manual Integration

## Scope

This runbook validates a test QQ account and a local NapCat/OneBot v11 process against local Core only. It does not deploy Core, alter Nginx, start a Worker, use a cloud database, apply a production migration, or send to a real group. Do not use a production QQ account.

The local deterministic composition uses SQLite, a hash embedding provider, and a deterministic assistant. Its readiness overrides are confined to `scripts/local_e2e/run_t09_backend.py`; Core production readiness still requires PostgreSQL with pgvector.

The Alembic history creates the PostgreSQL `vector` extension, so do not run `alembic upgrade head` against the SQLite deterministic database. When migration verification is required, use a dedicated local PostgreSQL development database with pgvector and an explicitly local `DATABASE_URL`; never use a cloud or production connection.

## Private Configuration

Create an ignored `.env.qq.local` from [.env.qq.example](../.env.qq.example). Keep it private and use locally generated test values:

```ini
QQ_CHANNEL_TOKEN=<local-random-channel-token>
QQ_OUTBOUND_ENABLED=false
QQ_NAPCAT_API_BASE_URL=http://127.0.0.1:<napcat-api-port>
QQ_NAPCAT_ACCESS_TOKEN=<local-napcat-token>
QQ_NAPCAT_TIMEOUT_SECONDS=5
```

`.env.qq.local` and `.env.local` are ignored by Git. The backend launcher reads only the five QQ settings above. It always sets `APP_ENV=test`, `ENABLE_DEV_AUTH=true`, and a local SQLite `DATABASE_URL`; private configuration cannot point the process at another database. Never put `DATABASE_URL`, provider credentials, service tokens, real QQ IDs, or captured OneBot bodies in this file or in the repository.

## Start Local Core

Start the deterministic local backend with outbound disabled:

```powershell
.\scripts\dev_backend.ps1 -Port 8010 -LocalConfigPath .env.qq.local
```

Check both endpoints locally:

```powershell
Invoke-RestMethod http://127.0.0.1:8010/health/live
Invoke-RestMethod http://127.0.0.1:8010/health/ready
```

Expected statuses are `ok` and `ready`. Do not start a Worker. The frontend is optional and is not part of the callback test.

## NapCat Preflight and Callback

Confirm locally, without printing secrets or full account identifiers:

- NapCat OneBot HTTP API is reachable at the loopback or test-LAN address in `QQ_NAPCAT_API_BASE_URL`.
- A test-only QQ account is logged in; report only a masked value or an eight-character hash.
- `QQ_CHANNEL_TOKEN configured=YES` and `QQ_NAPCAT_ACCESS_TOKEN configured=YES`.
- NapCat supports an `Authorization` request header for callback delivery.

Configure its callback target as:

```text
POST http://127.0.0.1:8010/channels/qq/onebot/events
Authorization: Bearer <QQ_CHANNEL_TOKEN>
```

If the NapCat callback implementation cannot send the authorization header, stop. Do not disable webhook authentication and do not put the token in a query string. A future authenticated local relay or an explicitly designed alternative is required.

## Phase A: Inbound, Outbound Disabled

With `QQ_OUTBOUND_ENABLED=false`, send one short private text from the test account. Verify locally that callback authentication succeeded, a `qq` OAuth identity and a private `qq:private:<masked>` session were created or reused, Chat Core produced a non-empty reply, and `channel_events.outbound_status` is `noop`. No `send_private_msg` call should occur.

Use only sanitized/masked identifiers in any local notes. Do not commit raw event captures, screenshots, or logs.

## Phase B: One Real Private Reply

Only after Phase A passes, set `QQ_OUTBOUND_ENABLED=true` in the ignored private file and restart the local backend. Send one new short private message to the test account. Verify the assistant reply is non-empty, one `send_private_msg` request is made, the account receives one reply, and the event shows `outbound_status=sent`.

Do not perform a group send in this milestone. Do not print or persist the NapCat access token.

## Phase C: Deduplication

Replay the same `raw_event_id` once through a controlled callback/fixture. Confirm the response carries the stored reply with `outbound.status=skipped_duplicate`, no second assistant message exists, and outbound send count is zero. `scripts/qq_send_fixture.ps1` can verify the generic local path with an explicitly supplied non-secret test token:

```powershell
.\scripts\qq_send_fixture.ps1 -BaseUrl http://127.0.0.1:8010 -ChannelToken <local-channel-token> -MessageId <same-id>
```

Never put a real token or event body into shell history, a script, a test, or a document.

## Phase D: Group Fixture Only

Keep outbound disabled or mocked. Use the fixture with dummy IDs:

```powershell
.\scripts\qq_send_fixture.ps1 -BaseUrl http://127.0.0.1:8010 -ChannelToken <local-channel-token> -MessageId 93001 -Group
```

Confirm the derived strategy is `qq:group:<dummy-group>:user:<dummy-user>`. Do not use this command for a real group callback or group send.

## Security and Current Limitations

- Check local logs before sharing anything: no channel token, NapCat token, Authorization header, database password, provider key, or full account/group ID may be present.
- Migration `20261002_0010_qq_outbound_status` is local-development only here. Do not run it against production.
- Only private/group plain text is supported. Media, files, voice, rich text, complex group policy, production deployment, Trace/Feedback work, and training workflows remain out of scope.
- The repository's fixture and mock tests prove the adapter protocol. A successful real-account callback/reply still requires an operator-provided local NapCat configuration and must be reported separately without secrets.