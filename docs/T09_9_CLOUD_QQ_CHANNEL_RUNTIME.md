# T09-9 Cloud QQ Channel Runtime

## Goal and Boundary

QQ is a persistent channel, so its webhook receiver, event database, Core process, and NapCat runtime belong in cloud infrastructure. A Windows computer is only for development, local NapCat debugging, Playwright/E2E, and the RTX 5090 Worker. It is never the public webhook endpoint, production NapCat host, or long-lived user-traffic entrypoint.

T09-9 is a plan and template milestone. It does not connect a QQ account, run NapCat, alter Nginx, deploy Cloud Core, migrate production PostgreSQL, or change backend business code.

## Current Cloud Components

Cloud Core already owns Control API/Chat Core, Users, Sessions, Messages, Persona, Memory, Knowledge, provider fallback, PostgreSQL, the authenticated QQ webhook, outbound sender capability, and `channel_events` deduplication. The QQ Channel is embedded in Core, not a separate service.

The token boundaries remain strict:

- `QQ_CHANNEL_TOKEN` authorizes only `POST /channels/qq/onebot/events` and must differ from `SERVICE_TOKEN`.
- A user token cannot access the QQ webhook; a service token cannot substitute for the QQ channel token.
- `QQ_NAPCAT_ACCESS_TOKEN` is used only by Core to call the NapCat HTTP API.
- Tokens never appear in URLs, browser code, image layers, database records, API responses, or logs.

Plain private and group text are the only supported messages. Group isolation remains `group:<group_id>:user:<user_id>`. Images, voice, files, rich text, group policy, and feedback/trace features remain out of scope.

## Recommended Topology

### Topology 1: Same-Host Cloud Runtime (Recommended)

```text
NapCat (cloud host, private container network)
  -> http://core:8000/channels/qq/onebot/events
  -> Core / ChatService / PostgreSQL

Core outbound -> http://inaba-napcat:<private-port>/send_private_msg
```

NapCat and Core share `inaba_internal`; neither callback nor NapCat API is public. This minimizes token exposure, avoids a public inbound QQ route, reduces latency, and fits the existing Podman model. Resource isolation, image provenance, and process supervision still need review.

### Topology 2: Separate NapCat Cloud Host

```text
NapCat (separate cloud host) -> HTTPS /tewi/channels/qq/onebot/events
  -> Nginx -> loopback Core -> PostgreSQL

Core -> authenticated private/VPN NapCat HTTP API
```

Use this only after TLS, an IP allowlist where possible, low request-size limit, rate limit, and a protected NapCat API network path are in place. The public webhook must be HTTPS. The existing production ingress is HTTP-only, so it must not transport a long-lived channel token for a real QQ callback. Until HTTPS, use same-host private networking, a VPN, or another authenticated encrypted tunnel; otherwise do not enable real QQ.

## Nginx and Paths

The current production Nginx route is `/tewi/ -> 127.0.0.1:1515/`; its trailing slash removes `/tewi`. Therefore the public QQ path, if separately enabled, is `POST /tewi/channels/qq/onebot/events` and reaches Core as `POST /channels/qq/onebot/events`.

For same-host private callback networking, do not create a public Nginx route. For a separate host, use [nginx-qq-channel.example.conf](../deploy/qq-channel/nginx-qq-channel.example.conf) as a review starting point inside the existing TLS server block. It requires a 64 KB body cap, 5/30/60-second proxy timeouts, per-IP rate limit, POST-only policy, and an access log format that never includes request headers or request bodies. Do not enable debug logging for this route.

Health checks remain loopback-only: `/health/live` for process liveness and `/health/ready` for Core, database, persona, and provider readiness. The NapCat integration also needs a local authenticated API reachability check; no endpoint is implemented in this milestone.

## Cloud Secret Management

Store real values in `/etc/inaba/inaba.env` with owner `root` and mode `0600`, a Podman secret, or the cloud provider's secret manager. Do not print the secret file. In embedded mode, project the required QQ variables into the existing Core container. For same-host NapCat, use a separate root-owned `/etc/inaba/napcat.env` only for the reviewed NapCat runtime.

Use [qq-channel.env.example](../deploy/qq-channel/qq-channel.env.example) only as a placeholder list. Secrets are never committed, copied into a container image, passed on a command line, sent in a query string, or exposed in Admin/Web UI.

## Podman and systemd Templates

[deploy/qq-channel](../deploy/qq-channel) contains templates only:

- [README.md](../deploy/qq-channel/README.md): embedded Core versus future extraction.
- [podman-run.example.sh](../deploy/qq-channel/podman-run.example.sh): creates a same-network, restartable NapCat container from a private env file.
- [systemd-inaba-qq-channel.service.example](../deploy/qq-channel/systemd-inaba-qq-channel.service.example): supervises the pre-created container.
- [nginx-qq-channel.example.conf](../deploy/qq-channel/nginx-qq-channel.example.conf): separate-host TLS route only.

No command in these templates is run automatically. A future deployment must review the selected NapCat image, its user/session persistence design, its local-secret handling, and its OneBot callback header support.

## Monitoring and Operations

At deployment time, retain non-sensitive counts and timestamps for webhook requests, authentication failures, deduplicated events, outbound success/failure, recent `channel_events`, and last inbound/outbound activity. Monitor Core live/ready health, PostgreSQL, and authenticated NapCat API reachability. Alert on sustained auth failures, outbound failures, absent expected callbacks, and Core readiness failure.

Existing logs must omit tokens, Authorization headers, request bodies, database passwords, provider keys, and full QQ/group identifiers. Operational reports use a masked value or a short hash. A read-only Admin projection of inbound count, outbound-enabled state, latest event timestamp, and failure count is future work, not T09-9 code.

## Future Deployment Acceptance

### Preflight

- DNS and TLS are ready for any public route.
- Core is healthy, the intended PostgreSQL revision is current, and no production migration is run ad hoc.
- `QQ_CHANNEL_TOKEN`, NapCat URL, and access token are configured but never printed.
- NapCat is reachable only over the selected protected path.

### Dry Run

- Keep `QQ_OUTBOUND_ENABLED=false`.
- Send a fixture event with the channel token over the actual planned network path.
- Verify authorization, user/session mapping, non-empty reply, `channel_events` persistence, and `outbound_status=noop`.

### Canary

- Use one test-only QQ account and one short private text.
- Enable outbound, verify exactly one reply and `outbound_status=sent`.
- Replay its event ID once and verify stored reply, no second assistant message, and no second send.

### Rollback

- Set `QQ_OUTBOUND_ENABLED=false` and restart Core through the approved procedure.
- For public topology, remove or disable the reviewed Nginx route/token; for same-host topology, stop the NapCat container.
- Keep Core and PostgreSQL running. No database rollback is normally necessary because existing events remain deduplicated audit records.

## Responsibility Split

| Windows local machine | Cloud runtime |
| --- | --- |
| Development, tests, Playwright/E2E, local NapCat debugging, RTX 5090 Worker | Production Web/API, PostgreSQL, Persona/Memory/Knowledge, Nginx/domain, QQ webhook, persistent NapCat or protected NapCat endpoint, monitoring/logs |
| Not a persistent QQ entrypoint, public webhook, production NapCat host, or user-traffic gateway | Owns persistent channel availability and restart policy |