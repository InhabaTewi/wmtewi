# T09-5 QQ Channel Foundation

## Scope

T09-5 adds a local/test HTTP adapter for OneBot v11-style QQ message events. It maps QQ sender and conversation data into the existing User, Session, Memory, Knowledge, Persona, provider-routing, trace, and message-persistence path by reusing `ChatService`. No real QQ account, NapCat process, QQ OAuth flow, production deployment, Nginx configuration, Worker, or outbound QQ API is started or changed.

## Webhook and Authorization

The inbound endpoint is:

`POST /channels/qq/onebot/events`

It requires `Authorization: Bearer <QQ_CHANNEL_TOKEN>`. `QQ_CHANNEL_TOKEN` is a distinct configuration secret; it is not stored in the database, returned from an API, logged, or included in this repository. The endpoint rejects missing, incorrect, and service-token credentials with `401`. Configuration that reuses `SERVICE_TOKEN` as `QQ_CHANNEL_TOKEN` is rejected, preserving the channel/service-token boundary.

This endpoint is intentionally outside `/api/*`: it has a dedicated channel-secret dependency rather than the service-token middleware or browser user-token dependency.

## OneBot Contract

The adapter accepts the minimal OneBot v11 message shape:

- `post_type=message`
- `message_type=private|group`
- `user_id`, `message_id` when available, `time`
- `message` or `raw_message`
- `sender.nickname` and optional `sender.card`

Only plain text is processed. Non-message events and blank text return `{ "action": "ignored" }`. CQ-code/media content or non-text message segments return `{ "action": "unsupported" }`. Images, voice, files, rich text, and outbound OneBot/NapCat calls are not implemented.

For processed input the response is `{ "action": "reply", "message": "..." }`. The calling adapter is responsible for sending that text back to QQ in a future milestone.

## Identity and Session Mapping

Each QQ sender is resolved through `oauth_accounts` with `provider="qq"` and `provider_subject=<QQ user_id>`. Missing identity creates an active `users` row with `auth_type="channel"` plus the OAuth account; no QQ token is saved and no Web auth token is issued or impersonated.

Session records are deterministic and owner-scoped:

- Private: `channel_user_key=<QQ user_id>`, `channel_session_key=private:<QQ user_id>`, session ID `qq:private:<QQ user_id>`.
- Group: `channel_user_key=<QQ user_id>`, `channel_session_key=group:<group_id>:user:<QQ user_id>`, session ID `qq:group:<group_id>:user:<QQ user_id>`.

The group strategy is supported and deliberately isolates each user within a group. Every QQ session has `channel="qq"`, `owner_user_id` set to the mapped user, and legacy `sessions.user_id` set to the same UUID string for existing Chat/Core memory semantics.

## Idempotency

Migration `20261002_0009_qq_channel_foundation` adds `channel_events`. It stores channel, raw event ID, channel identity/session keys, mapped user/session references, optional message ID, status, and persisted reply text. The database enforces unique `(channel, raw_event_id)`.

OneBot `message_id` becomes `raw_event_id=message:<message_id>`. When unavailable, the adapter derives a deterministic SHA-256 ID from the channel, sender, channel session key, normalized content, and timestamp. A repeated completed event returns the stored reply without invoking `ChatService` again, preventing a duplicate assistant message.

## Deliberate Limits and Next Steps

- No real QQ production account, NapCat connection, WebSocket client, or OneBot `send_msg` call.
- No QQ OAuth, token persistence, group moderation, mention rules, media, file, or rich-text support.
- No Web/Admin configuration UI or channel-secret display.
- No feedback dataset, training, or production migration application.

To connect a real adapter later, configure a distinct runtime-only `QQ_CHANNEL_TOKEN`, make the external OneBot/NapCat bridge POST normalized events to this webhook, and have that bridge send only `action=reply` content. Validate it first against local/test Core and retain the current per-user group isolation behavior.