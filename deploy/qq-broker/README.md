# QQ Login Broker

`apps.qq_broker` is the only host-side process permitted to invoke fixed Podman commands for the configured NapCat canary. It serves a Unix socket at `/run/inaba/qq-login-broker.sock`; a Unix socket is stricter than a TCP loopback listener and remains inaccessible from public networks.

The broker accepts only `X-Inaba-Broker-Token` from its root-owned token file. It exposes no shell, container name, target recipient, token, cookie, session, or QR URL input. Its only mutable actions are the fixed runtime/login/test-send allowlist.

Before enabling Core integration, mount only the socket and broker token into Core read-only and set `QQ_BROKER_ENABLED=true`, `QQ_BROKER_SOCKET=/run/inaba/qq-login-broker.sock`, and `QQ_BROKER_TOKEN_FILE=/run/inaba/qq-login-broker.token`. Do not mount the Podman socket, NapCat config, or NapCat credentials into Core.

The optional test-send target is configured only in `/etc/inaba/qq-login-broker.env`; when absent, the broker returns `not_configured` without sending anything.