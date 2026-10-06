# T09-13C E2E Bootstrap Repair Report

`E2E_BOOTSTRAP_REPAIR=PASS`

The former script-path invocation imported the root workspace package. The repaired startup explicitly sets `PYTHONPATH` to `.build-4777431` and verifies, before Core starts, that both application and `User` model source files are under that root and that `User.role` exists. Alembic head is `20261006_0016`.

Runtime sentinel passed: health endpoints returned `200`, anonymous `/me` returned `401`, admin `/admin/users` returned `200`, and viewer `/admin/users` returned `403`. Create responses were verified not to contain password/hash fields.

The E2E login helper clears local storage only after navigating to the candidate origin, preventing stale bootstrap state and avoiding `about:blank` storage access. Production DB contacted: NO. NapCat/QQ not started.

## Root Sync 2 Revalidation

The root selective-sync allowlist had omitted `apps/web/scripts/candidate-preview.mjs`. The minimal loopback-only preview harness and its required root `VITE_APP_BASE` build configuration were synchronized. A fresh root-source disposable Core and the root-built `dist` were used for this rerun; no isolated preview process was used as evidence.

The root preview smoke check passed for `/tewi/`, a hashed bundle asset, and stripped `/tewi/auth/login` proxying. Root built-candidate Playwright completed with `2 passed`, including the 390px assertion. Production DB contacted: NO. NapCat/QQ not started.