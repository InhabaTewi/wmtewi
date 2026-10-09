# T09-21B QQ Login Broker

## Result

| Check | Result |
| --- | --- |
| Broker implemented | PASS |
| Broker loopback-only | PASS (Unix socket only) |
| Broker auth | PASS |
| Allowlist actions | PASS |
| Core broker integration | PASS (mock client) |
| Admin QQ APIs | PASS |
| Dialogue Lab QQ panel | PASS |
| QR display | PASS (mock bytes) |
| Login polling | PASS (mock browser flow) |
| Audit records | PASS |
| Credential redaction | PASS |
| Non-admin denied | PASS |
| Frontend tests | PASS |
| Backend tests | PASS |
| Browser E2E | PASS |
| 390px | PASS |
| Production health | NOT_RUN |
| Real broker canary | NOT_RUN |
| Real QQ scan | NOT_RUN |
| Test message send | NOT_CONFIGURED |
| Production changed | NO |
| Nginx changed | NO |
| NapCat changed | NO |
| QQ login | NO |
| QQ message | NO |

## Security Boundary

- The host broker is a fixed-function FastAPI service. It accepts only the broker token from a root-owned file and its Unix socket has no public network exposure.
- The broker executes only fixed Podman `inspect`, `start`, and explicitly enabled `stop` operations for the configured canary container. It never accepts a command, container name, destination, or message from Core or the browser.
- Core uses the mounted Unix socket and a read-only broker token file. Core does not receive the Podman socket, NapCat config, or NapCat credentials.
- Broker QR URLs remain in broker memory and are fetched only as QR image bytes. Core serves those bytes to authenticated administrators with `Cache-Control: no-store, private`; no QR URL/image is added to audit records, reports, or browser storage.
- Test send is disabled by default. A root-only dedicated test target is required before it can be enabled; absent configuration returns `not_configured` without a send.

## Deployment Prerequisite

The included systemd and Core mount templates require an approved root-owned broker token file and a controlled Core replacement to mount only `/run/inaba/qq-login-broker.sock` and its token. This work did not install the service or alter the active Core/NapCat runtime.

## Automated Validation

- `PYTHONPATH=. pytest -q tests/test_qq_broker.py tests/test_qq_login_broker_client.py tests/test_qq_login_api.py`
- `T09_E2E_BASE_URL=http://127.0.0.1:15121 npx playwright test e2e/dialogue-lab-qq-login.spec.ts`

## Blocking Issues

- Full-suite updater contract tests require Git Bash, which is unavailable on this Linux host. The remaining portable backend suite passed with that test group excluded.
- `tests/test_deployment_assets.py` attempts to call `pytest.skip` without importing `pytest` when Git Bash is absent. This is a pre-existing test-harness defect outside the broker change.
- Production enablement still requires an approved root-owned token file, broker systemd installation, and a controlled Core replacement with the socket/token mounts. Those actions were intentionally not performed, so real broker canary, scan, and message validation remain not run.