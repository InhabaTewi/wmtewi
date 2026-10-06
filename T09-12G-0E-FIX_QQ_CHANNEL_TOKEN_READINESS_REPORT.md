# T09-12G-0E-FIX-1: QQ Channel Token Readiness Report

## Scope

Investigate the observed isolated-candidate behavior where adding
`QQ_CHANNEL_TOKEN` coincided with `/health/ready` returning `503`, while QQ
webhook bearer authorization worked. No cloud configuration, container, QQ
login, QR code, NapCat runtime, image, database, or production script was
changed during this work.

## Root Cause Analysis

The inspected readiness implementation is core-only. `readiness_report()`
checks database, persona, LLM, and embedding readiness; it does not read QQ
inbound authorization or outbound NapCat configuration. QQ authorization is
handled separately by `require_qq_channel_authorization()`, and outbound
delivery remains optional.

History confirms the readiness function predates the QQ channel foundation and
has not added QQ checks. Therefore the reported candidate `503` cannot be
reproduced from the inspected source merely by setting `QQ_CHANNEL_TOKEN`.
The cloud-side triggering condition remains unproven and needs candidate-side
ready-response/check logs or an image revision comparison if it recurs.

The local gap was missing explicit regression coverage for this separation of
concerns. The fix protects the intended contract against future changes.

## Changes

- `tests/test_health_and_auth.py`
  - Added parameterized `/health/ready` coverage for no QQ token, a configured
    QQ token, and configured QQ token plus outbound enabled with no NapCat API
    configuration.
  - All core checks are mocked healthy; each case must return `200` and
    `status: ready`.
  - The response is checked to ensure the test-only channel token is not
    exposed.
- `tests/test_qq_channel_api.py`
  - Added valid channel authorization plus malformed request-body coverage.
  - The endpoint must reach FastAPI validation and return `422`, rather than
    an authorization or server error, without exposing the test-only token.

## Before And After

Before this change, the intended readiness isolation was implemented but not
directly tested for token-only or optional-outbound configurations.

After this change, the contract is enforced: enabling QQ inbound bearer auth or
an incompletely configured optional outbound sender cannot make global core
readiness fail when all required core dependencies are healthy.

## Validation

- Focused readiness and QQ webhook tests: `33 passed, 1 skipped`.
- Related QQ outbound, T09 smoke, and auth tests: `15 passed`.
- Python compilation for `apps`, `packages`, and `tests`: passed.
- `git diff --check`: passed.
- Full pytest suite: three unrelated pre-existing/environment failures:
  - Core-only updater mock guard did not observe Core becoming live and ready.
  - Deployment shell validation failed due Windows/WSL path conversion for
    `bash -n`.
  - Inference job cleanup expected one deletion but received zero.

No token value is recorded in this report.