# R13-08 Worker binding

## Candidate configuration

- Worker ID: `r13-08-web-01`
- Running Core binding: `WEB_POOL_WORKER_ID=r13-08-web-01`
- Probe result: `WORKER_BINDING=READY`
- Bootstrap Podman secret: `wmtewi-r13-08-worker-bootstrap`
- Core secret file: `/run/secrets/r13-08-worker-bootstrap`, root-readable
- Bootstrap file permissions: root-owned mode `0600`; container secret mount
  mode `0400`
- Registered Worker rows for this ID: `0`

The bootstrap value was generated for this candidate, retained in the protected
R13-08 store, mounted into Core, and compared to the in-container secret
without printing the value. The file is present in the protected Windows
handoff directory. It has not been consumed; no Worker was registered and no
heartbeat/status was fabricated.

`WORKER_BINDING=READY` confirms only the configured identity. The Windows
Worker remains offline until the approved first registration. The Windows
controller's existing registration flow should persist the returned
long-lived Worker token in its private per-candidate token store.

## Handoff boundary

The deployment host could not resolve the SSH alias `AliyunServer2`; therefore
the remote SSH UID/GID, host-key validation and actual SCP retrieval have not
been verified. The bootstrap is prepared and protected, but direct Windows
retrieval is not yet attested.
