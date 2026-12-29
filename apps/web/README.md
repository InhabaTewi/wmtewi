# Inaba Web

The React/Vite frontend includes the R12 review console at `/tewi/#/admin/r12-review`.
It is restricted to administrators. Passive and proactive candidates remain drafts
until an administrator explicitly confirms a decision; confirmation places a
message in the QQ Outbox and does not itself prove delivery.

Review context freezes the active Persona version, matching session history and
confirmed identity-scoped memories. Until a QQ-to-principal authorization mapping
exists, candidate generation may search only unbound public knowledge; a
principal-bound knowledge service is rejected rather than searched.

## Local frontend checks

From `apps/web`:

```powershell
npm ci
npm test
npm run build
npm run lint
```

After `npm run build`, run `npm run e2e -- chat-runtime.spec.ts` to check Chat
against mocked endpoints and the local `dist` bundle without a server. Chat
shows model controls and on-demand speech only when the authenticated runtime
is enabled. Mode and external analysis consent are held in memory per session;
changing the mode resets consent. No global provider settings are changed.

The default Playwright review-console tests use network mocks. The separate
`r12-review-live.spec.ts` requires an explicitly started isolated synthetic API
and Vite server; set `R12_REVIEW_E2E_EVIDENCE` and optionally
`R12_REVIEW_API_URL` / `T09_E2E_BASE_URL` to opt in. It must not be pointed at
production or a real QQ connection.

Tests that log in require `T09_E2E_PASSWORD`. The user-management browser test
also requires `T09_E2E_ALLOW_USER_MANAGEMENT=true` because it creates and disables
a test account. No account password is stored in this source tree.

The frontend build does not deploy itself or change the active C20 staging
version. Real local-model inference, real QQ transport, production Persona
activation, and external-provider modes require separate isolated acceptance.
