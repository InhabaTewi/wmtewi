# R13-08 GTE runtime configuration

## Deployed configuration

- GTE enabled: `PERSONAL_GTE_ENABLED=true`
- Model: `Alibaba-NLP/gte-Qwen2-1.5B-instruct`
- Dimensions: `1536`
- Core socket path: `/run/wmtewi-embedding-r13-08/gte.sock`
- Host socket directory: dedicated R13-08 directory, mode `0700`
- Core mount: whole directory, read-only
- Bearer: Podman secret `wmtewi-r13-08-embedding-api-key`, injected as
  `EMBEDDING_API_KEY`
- Chat timeout: `2` seconds
- Conflicting `EMBEDDING_BASE_URL`: removed

The source Bearer and Core-injected value were compared internally; only a
match result was emitted. A temporary R13-08 Unix socket was created, observed
inside the running Core mount, and removed. That proves directory/socket
visibility only; it is not GTE authentication, model readiness, embedding, or
semantic-search acceptance.

## Not yet connected

The real Windows GTE service has not connected. The probe correctly reports
`REVERSE_GTE=PENDING`. The SSH alias `AliyunServer2` is unresolved from this
host, so the remote account UID/GID cannot be verified. The socket directory
is currently root-owned mode `0700`; do not start the reverse tunnel until
the approved SSH owner is confirmed and the directory ownership is set for
that account. The private Windows config therefore leaves
`remote_socket_uid` unset.
