# QQ Channel Cloud Runtime Templates

These are planning templates only. They do not create a container, change Nginx, apply a migration, or connect a QQ account.

## Mode 1: Embedded Channel in Core

The current implementation embeds the QQ webhook and optional outbound sender in `inaba-core`. There is no separate QQ Channel application to deploy. The Cloud Core receives `POST /channels/qq/onebot/events`, deduplicates the event in PostgreSQL, invokes `ChatService`, and optionally calls the configured NapCat HTTP API.

Add the QQ variables from `qq-channel.env.example` to a root-owned `/etc/inaba/inaba.env` (or an equivalent secret manager projection), then restart only through the reviewed Core deployment procedure. The file must remain `0600`, outside Git and container images.

## Mode 2: Long-Lived NapCat Runtime

For the recommended first deployment, run NapCat on the same cloud host or private container network as Core. Create a private `/etc/inaba/napcat.env` from the minimal values required by the reviewed NapCat image. `podman-run.example.sh` gives the intended network, restart, and secret-file shape. The systemd template supervises the already-created container.

`NapCat -> Core` must use the internal `http://core:8000/channels/qq/onebot/events` callback on `inaba_internal`. Core outbound uses the internal NapCat service URL. Neither route is publicly exposed in this topology.

An independent future channel service is not implemented. Do not duplicate webhook deduplication, identity mapping, or ChatService orchestration until a separately reviewed extraction design exists.

## Before Any Apply

- Use a test QQ account and a reviewed NapCat image only.
- Keep QQ secrets in a root-owned secret manager or `EnvironmentFile`, never in Git, command arguments, image layers, URLs, logs, or browser code.
- Use [nginx-qq-channel.example.conf](nginx-qq-channel.example.conf) only for the separate-host HTTPS topology; it is not needed for same-host internal callbacks.
- Read [T09-9 Cloud QQ Channel Runtime](../../docs/T09_9_CLOUD_QQ_CHANNEL_RUNTIME.md) for acceptance and rollback steps.