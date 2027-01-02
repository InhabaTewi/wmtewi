# R13-08 Windows preflight

The original Windows-compatible probe was run directly against the deployed
Core using its full SHA, port `25236`, Worker ID `r13-08-web-01`, and profile
`r13-08`. Exact non-sensitive output:

```text
CORE_SHA=d14774d619497b2de90e4dbb3e9d64437d1edcd0
WORKER_BINDING=READY
EXTERNAL_PROVIDER_CONFIGURATION=ENDPOINT_POLICY_PRESENT
ENABLED_PROVIDER_SCOPE=CONTRACT_ONLY
MODEL_MODE=PER_SESSION_DEFAULT_LOCAL_ONLY
REVERSE_GTE=PENDING
PERSONAL_GTE_ENABLED=True
PERSONAL_BACKGROUND_WORK_ENABLED=True
WEB_MANAGED_MODELS_ENABLED=True
```

This satisfies the cloud-side binding and feature-configuration checks. It
does not claim that a Worker or GTE socket is online, nor that real model
inference occurred.

The private candidate config pins matching Core/Web SHAs, Worker ID, ports,
and `/tewi/`. The private GTE config includes the R13-08 socket path, model,
CPU thread count and local port; the Windows Python/model paths remain
Windows-local inputs. `remote_socket_uid` is intentionally null pending SSH
identity verification.

The only preflight blocker is the unverified remote SSH owner/host-key path:
the deployment host returned a name-resolution error for `AliyunServer2`.
Do not treat this as a successful Windows connection or start the GTE tunnel
until that identity is verified.
