# T09-13C Sync To Root Report

`ROOT_PREVIEW_HARNESS_SYNC=PASS`

## Sync Scope

- The original selective-sync allowlist omitted `apps/web/scripts/candidate-preview.mjs`.
- Added the self-contained, loopback-only candidate preview harness from the validated isolated export.
- Added the required `base: process.env.VITE_APP_BASE ?? '/'` build option in `apps/web/vite.config.ts` so the root production bundle emits `/tewi/assets/*` URLs.
- No `dist`, `node_modules`, test results, Playwright reports, traces, videos, screenshots, environment files, or database files were synchronized.

## Root Validation

- Root preview started on `127.0.0.1` with the root production `dist` and a fresh disposable SQLite Core.
- `/tewi/` and its hashed JavaScript asset returned `200`.
- `POST /tewi/auth/login` reached the disposable Core at the stripped `/auth/login` path and returned the expected validation `422` for an empty request body.
- Root built-candidate Playwright validation passed: `2 passed`, including admin/viewer RBAC and the 390x844 layout assertion. Trace capture was disabled.

Production was not deployed. No production database was contacted. NapCat was not started, QQ was not logged in, and no QQ message was sent.