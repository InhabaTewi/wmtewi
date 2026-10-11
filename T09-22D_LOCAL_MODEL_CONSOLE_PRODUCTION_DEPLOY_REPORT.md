# T09-22D Local Model Console Production Deploy Report

## Result

Deployment did not cut over. The active production Core and Web release were retained because the required new Core image did not complete its build and could not be smoke-tested.

## Preflight

- Production live and ready health checks: PASS.
- Target source commit and T09-22C report: PASS.
- Production Alembic revision via the running Core context: `20261008_0018 (head)`.
- Database migration required: NO.
- Current production build metadata: SPA fallback for the older release, non-blocking under the deployment-aware preflight rule.
- Staged target Web metadata and static assets: PASS for commit `a2b3244`, application base `/tewi/`, and API base `/tewi`.
- Existing Core rollback images: retained.

## Staging

A new Web release was staged alongside existing releases, but the active Web symlink was not changed. The Core build did not finish its dependency-install layer after an extended period with no progress. The target image was therefore unavailable for smoke testing.

The new Web UI depends on the new local-model administration API, so Web cutover was deliberately not attempted without the corresponding verified Core image.

## Validation

- Active production health after the aborted build: unchanged from preflight.
- Core changed: NO.
- Active Web changed: NO.
- Database changed: NO.
- Nginx changed: NO.
- Windows worker touched: NO.
- Training executed: NO.
- NapCat and QQ actions: NO.
- Rollback required: NO, because no production cutover occurred.

## Blocking Issue

The target Core container image must build successfully and pass smoke validation before the deployment can proceed. Re-run from the staged source after the dependency-download environment is available, then repeat the existing deployment-aware preflight before any Core or Web cutover.
