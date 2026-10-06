# T09-12C QQ Route Source Check

## Verified Route and Authorization

- Route: `POST /channels/qq/onebot/events` in `apps/control_api/main.py`.
- Authorization: `require_qq_channel_authorization` accepts only the distinct `QQ_CHANNEL_TOKEN`; service and browser tokens are not substitutes.
- The route adapts supported OneBot private/group text messages, invokes `QQChannelService`, and returns a safe action/message/outbound status projection.

## Event Persistence and Deduplication

- `ChannelEvent` persists to `channel_events` in `packages/persistence/models.py`.
- The database has unique constraint `uq_channel_events_channel_raw_event_id` over `(channel, raw_event_id)`.
- OneBot message IDs become `message:<id>`; missing IDs use a deterministic SHA-256-derived event ID.
- A replay returns the stored reply and `skipped_duplicate`, without generating another assistant message or outbound send.

## Outbound Behavior

- `NoopQQOutboundSender` is the default safe sender and reports `noop` without a network request.
- `NapCatHttpQQOutboundSender` is an optional runtime-only sender for OneBot `send_private_msg` and `send_group_msg` calls.
- Failed sends retain the persisted reply and record only a sanitized failure code; duplicate events do not resend.

## Configuration Names Only

The implementation recognizes these runtime-only names: `QQ_CHANNEL_TOKEN`, `QQ_OUTBOUND_ENABLED`, `QQ_NAPCAT_API_BASE_URL`, `QQ_NAPCAT_ACCESS_TOKEN`, and `QQ_NAPCAT_TIMEOUT_SECONDS`. Values must come from an operator-controlled secret source and must never be committed, printed, placed in a URL, or included in package artifacts.

## Fixture and Test Coverage

- `scripts/qq_send_fixture.ps1` and `scripts/send_qq_fixture.ps1` provide dummy OneBot-shaped fixture posts.
- `tests/test_qq_channel_api.py` covers distinct token authorization, private/group session mapping, deterministic deduplication, and noop replies.
- `tests/test_qq_outbound_api.py` covers private/group outbound sender behavior, sanitized failures, duplicate no-resend behavior, and bearer-header use without token exposure.
- `tests/test_t09_smoke.py` covers private/group fixture processing and duplicate event behavior.

These tests and fixtures are source-level evidence only. They neither run a real QQ login nor start NapCat.