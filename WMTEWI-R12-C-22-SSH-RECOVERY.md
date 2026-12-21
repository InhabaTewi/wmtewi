# WMTEWI R12-C-22 SSH Recovery

## Dedicated tunnel recovery

A new loopback-only test tunnel was used; no shared Worker/GTE tunnel was stopped. With strict host-key checking enabled, the owned tunnel exit was detected at `2026-12-21T10:23:49.917665Z`. `TunnelManager.recover_if_exited()` reported recovery at `2026-12-21T10:23:51.122047Z`, a 1.204-second interval, and the Core live endpoint returned true.

The dedicated test listener and both test tunnel processes were confirmed closed afterward. The 30-minute runtime observation also successfully reopened its dedicated SSH check on all 61 samples. The original shared tunnel was not interrupted.

**SSH_AUTO_RECOVERY: PASS.**

Local-only recovery evidence SHA-256: `e5f425760b5f471c3eb173f35c14e3deceaa4a0bd96c92d4eaa1d3d60ddf4ab4`.
