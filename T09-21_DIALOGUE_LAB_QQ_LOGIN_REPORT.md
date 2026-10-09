# T09-21 Dialogue Lab Admin QQ Login

## Delivered

- Admin-only QQ login status, QR image, and action endpoints under `/admin/dialogue-lab/qq-login`.
- Confirmation-gated `start`, `prepare`, `cancel`, and `test_send` actions with `AdminOperationAuditEvent` records.
- A strict `QQLoginBroker` boundary injected through runtime composition. The default `SafeQQLoginBroker` rejects operations.
- Dialogue Lab QQ login panel with in-memory QR blob URLs, no browser storage, `no-store` QR fetches, polling while login is pending, and explicit confirmations.

## Secret Handling

- Broker payloads are projected to an allowlisted status schema; unknown values, including tokens and cookies, never reach the API response.
- QR data is returned only as authenticated `image/png` bytes with `Cache-Control: no-store, private`; it is never serialized into JSON or audit metadata.
- Audit records contain only action, outcome, request ID, confirmation result, safe runtime state, and whether a reason was supplied.

## Production Boundary

The active Core container has no Podman socket, host-command mount, or private NapCat endpoint alias. No reviewed host QQ login broker currently exists. As a result, production remains default-deny and presents `unavailable` rather than attempting any QQ runtime operation.

To enable real login, deploy a separately reviewed host-side broker that implements the `QQLoginBroker` protocol and is explicitly injected at Core startup. It must own the root-only NapCat configuration, use fixed canary-only test-send targets, never log or persist QR/session material, and expose no arbitrary command or destination inputs. Do not grant Core a Podman socket or bypass the broker with browser-to-NapCat access.

## Validation

- `PYTHONPATH=. pytest -q tests/test_qq_login_api.py`
- `PYTHONPATH=. pytest -q tests/test_runtime_composition.py`
- `npm run typecheck`
- `npx vitest run src/QQLoginPanel.test.tsx`