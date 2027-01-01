# R13-08 Aliyun execution summary

**Decision: PARTIAL — not yet ready for real-provider integration.**

The isolated R13-08 stack is deployed and its database is at Alembic revision
`20270103_0043`. Core and the rebuilt Web are reachable only on loopback. The
Web bundle was rebuilt with the correct `/tewi/` and `/tewi` bases and verified
in Chromium; the protected R13-07 Core and Web remained healthy.

Verified with synthetic identities and the HTTPS `CONTRACT_PROVIDER`:

- Authorized EXTERNAL_ONLY chat completed and persisted through refresh.
- Current-question-only requests omitted synthetic memory; revoked or absent
  authorization was rejected before the Provider received a request.
- Provider usage, unknown-usage estimates, error responses, timeout and
  cancellation were recorded without sending real-user data or using a real
  provider key.
- The admin ledger displayed safe failure diagnostics (including
  `upstream_401` and `upstream_429`) rather than hiding them.
- A real Web password change rejected an incorrect current password, revoked
  the old User B session and left User A's session valid. The original
  synthetic User B password was restored.
- Web upload explicitly reported that private GTE indexing is unavailable;
  no document was indexed and no Provider call was made.

The full 25-item Provider administration checklist, all seven successful
outbound data scopes, HYBRID_AGENT completion with a local final answer, real
GPU/GTE operation and real-provider connectivity are not verified. Do not
represent the contract endpoint as a commercial provider. See
[remaining issues](./12-REMAINING-ISSUES.md) and the [final answers](./15-FINAL-REPORT.md).

Core source SHA: `6f1d18aafe5f68e23fe37ed88f926f8b499df58a`.
Web build source SHA: `b6952a1f973431dfaecb17a9cba46439875389a`,
`app_base=/tewi/`, `api_base=/tewi`.
