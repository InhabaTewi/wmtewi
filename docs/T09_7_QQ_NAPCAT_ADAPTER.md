# T09-7 Real QQ / NapCat Adapter Preparation

## Scope

T09-7 retains the existing OneBot callback webhook and makes outbound text delivery optional for local NapCat/OneBot development. It does not start a QQ account, NapCat process, or production bot. It does not modify Nginx, deploy Core, apply a production migration, persist a QQ token, or add media, rich text, group-policy, feedback, or admin configuration features.

## Inbound Callback

Configure a local OneBot v11/NapCat HTTP callback to send events to:

`POST /channels/qq/onebot/events`

The callback requires `Authorization: Bearer <QQ_CHANNEL_TOKEN>`. Keep this channel token distinct from `SERVICE_TOKEN` and user bearer tokens. Private and group text behavior remains unchanged:

- Private session: `qq:private:<user_id>`.
- Group session: `qq:group:<group_id>:user:<user_id>`.
- Only text is accepted; images, voice, files, CQ media, and rich text are ignored or unsupported.

The webhook always returns the Core reply. A success response now includes an outbound summary:

```json
{
  "action": "reply",
  "message": "...",
  "outbound": { "enabled": false, "status": "noop" }
}
```

## Optional Outbound Sender

The default is `NoopQQOutboundSender`; it performs no network call. Set these runtime-only values to opt in locally:

```ini
QQ_OUTBOUND_ENABLED=true
QQ_NAPCAT_API_BASE_URL=http://127.0.0.1:3000
QQ_NAPCAT_ACCESS_TOKEN=replace-with-local-token
QQ_NAPCAT_TIMEOUT_SECONDS=5
```

Use [.env.qq.example](../.env.qq.example) as a dummy-value reference only. Do not commit a local copy or a real NapCat/QQ token.

When enabled and configured, `NapCatHttpQQOutboundSender` sends OneBot v11 HTTP requests with a bearer header:

- `POST {base_url}/send_private_msg` with `user_id` and `message`.
- `POST {base_url}/send_group_msg` with `group_id` and `message`.

No token is sent in a query string, response, trace, database column, or log message. The sender only records a sanitized failure code such as `http_500` or `timeout` in `channel_events.outbound_error_code`.

## Delivery and Deduplication

Migration `20261002_0010_qq_outbound_status` adds `outbound_status`, `outbound_sent_at`, and `outbound_error_code` to `channel_events`.

Core persists the assistant reply before attempting outbound delivery. A failed NapCat request returns `outbound.status="failed"`; the chat/event remain processed and the assistant is not generated again. A duplicate event returns the stored reply with `outbound.status="skipped_duplicate"` and never sends another QQ reply. A successful event reports `sent`; disabled mode reports `noop`.

## Local Fixture and Mock Testing

Run local Core with the T09 development script, then send OneBot-shaped callbacks without a real NapCat connection:

```powershell
.\scripts\dev_backend.ps1
.\scripts\qq_send_fixture.ps1
.\scripts\qq_send_fixture.ps1 -Group -MessageId 90002
```

The focused test suite uses an HTTP mock transport and recording sender to verify private/group payloads, bearer authentication, failed delivery behavior, and duplicate no-resend behavior. It never calls a real NapCat endpoint.

## Manual Local NapCat Readiness

For a manual local-only NapCat check, first set distinct private values in an ignored environment file, set `QQ_OUTBOUND_ENABLED=true`, and point `QQ_NAPCAT_API_BASE_URL` at a loopback NapCat API. Confirm a private text event returns `sent`; repeat the same OneBot `message_id` and confirm `skipped_duplicate`. Do not use a production QQ account or production Core in this milestone.