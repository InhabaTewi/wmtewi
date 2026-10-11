# T09-22D Local Model Console Production Deploy Report

## Result

Deployment completed with the T09-22 local model Core image and Web release active. The prior Core container and Web release remain available for rollback.

## Preflight

- Production live and ready health checks: PASS.
- Target source commit and T09-22C report: PASS.
- Production Alembic revision via the running Core context: `20261008_0018 (head)`.
- Database migration required: NO.
- Current production build metadata: SPA fallback for the older release, non-blocking under the deployment-aware preflight rule.
- Staged target Web metadata and static assets: PASS for commit `a2b3244`, application base `/tewi/`, and API base `/tewi`.
- Existing Core rollback images: retained.
- Target Core image: PASS.

## Cutover

- Core image: `localhost/inaba-core:t09-22d-a2b3244-local-model-console`.
- Web release: `a2b3244-local-model-console`.
- Core changed: YES.
- Web changed: YES.
- Database migration: NO.
- Nginx changed: NO.
- The former Core container was retained under a rollback name and the former Web release directory remains intact.

## Production Validation

- Public live and ready health: PASS.
- Target Web build metadata: PASS.
- Root login route: PASS, not used.
- Unauthenticated local-model overview and validation API requests: PASS, both rejected with 401.
- Activated static asset credential scan: PASS.
- Unauthenticated 390px route rendering: PASS, without horizontal overflow.
- Candidate browser E2E completed before deployment covers the administrator console, non-admin denial, mock training, evaluation, Worker, Playground, and 390px console workflow.
- Production administrator and non-admin browser login flows were not re-executed because no production credentials were available and this task prohibited creating or changing production users.
- Windows worker touched: NO.
- Training executed: NO.
- NapCat and QQ actions: NO.
- Rollback required: NO.

## Residual Validation Note

The deployment itself has no technical blocker. A production administrator and non-admin browser login can be re-run by an authorized operator to complete role-based browser evidence without creating test users or exposing credentials.
