# T09-22D Preflight Fix Report

## Scope

This task repaired deployment-preflight verification only. No production cutover, Core or Web release switch, database migration, database write, Nginx change, NapCat action, QQ action, Windows worker start, or model training was performed.

## Build Metadata Diagnosis

The active production Web release does not contain `build-info.json`. The existing `/tewi/` static configuration therefore serves the single-page application fallback for a request to that missing path. This is `CURRENT_BUILD_INFO=SPA_FALLBACK`, not a failure of a future staged release.

Historical releases may contain metadata, but it is not a guaranteed property of the currently active older release. The deployment preflight must not treat the old release fallback as target-artifact failure.

## Corrected Build Metadata Rule

The Web build now writes `build-info.json` into its output directory. A target release must be staged and must contain metadata with all of the following values:

- target commit
- application base `/tewi/`
- API base `/tewi`

The read-only T09-22D preflight helper reports the current release state separately, then fails only if target staged metadata is missing or mismatched. HTTP metadata validation should be performed against a candidate preview or after an approved release switch, never inferred from the old production SPA fallback.

## Alembic Diagnosis and Verification

Running `alembic current` from the source environment used its local default configuration, which is not the production Core runtime database context. The correct read-only method is to execute `alembic current` inside the already-running production Core container. This uses the same runtime configuration without exposing its values and does not run a migration.

Result:

- Production Alembic revision: `20261008_0018 (head)`
- Method: `core-runtime-context`
- Database changed: NO

## Validation

- Current production build metadata: SPA_FALLBACK.
- Target staged Web metadata: PASS for commit `a2b3244`, application base `/tewi/`, and API base `/tewi`.
- Production Alembic revision verification: PASS.
- Deployment asset tests and preflight shell syntax: PASS, with the repository's Windows-only shell validation skipped under its existing platform guard.
- Production changed: NO.

## Rerun Decision

The T09-22D deployment preflight can be rerun using the deployment-aware helper and a newly staged release. No production resources were changed during this repair.
