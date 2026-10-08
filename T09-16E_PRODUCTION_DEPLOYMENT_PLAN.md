# T09-16E Production Deployment Plan

## Scope And Evidence

- Backend final commit: `8ad8f11`
- Runtime-tested backend commit: `b3bc318`
- Proposed Core image: `localhost/inaba-core:t09-16e-8ad8f11`
- Runtime-tested candidate image: `localhost/inaba-core:t09-16-admin-ops-b3bc318`
- Frontend commit: `909aab6`
- Proposed web release: `909aab6-admin-operations-console`
- Target Alembic head: `20261008_0018`
- Candidate reports: T09-16D final, operations, graph import, and Fixed QA reports are present.

This document is a deployment plan only. It performs no deployment action.

## Read-Only Production Summary

- Public `/tewi/health/live`: HTTP 200.
- Public `/tewi/health/ready`: HTTP 200.
- Public build metadata reports current commit `43a9746`, application base `/tewi/`, and API base `/tewi`.
- Current web pointer targets release `43a9746-dialogue-lab-rolecard`.
- Multiple previous web releases and archived release artifacts exist for rollback.
- Existing backup manifests and a pre-T09 database dump are present.
- Current runtime inventory contains multiple Core containers and an active NapCat canary.
- Free disk space is approximately 5.3 GiB; available memory is approximately 2.3 GiB.

The current database revision, active Core owner, complete Nginx routing state, and backup freshness must be verified by the approved production operator during the deployment window without exposing sensitive values.

## Excluded Scope

- Historical graph export: `BLOCKED_EXPORT_REQUIRED`.
- No import of old qqBot graph data.
- No persistent production Neo4j deployment without separate approval.
- No NapCat start, QQ login, or outbound QQ action.
- No gateway creation.
- No Nginx change unless a separately approved routing change is required.

## Preflight

1. Confirm the approved source and release artifacts match the commits above.
2. Confirm the four T09-16D reports and this plan are reviewed.
3. Record public-safe current Core image, web pointer, Alembic revision, health results, rollback image, and rollback web release.
4. Reconcile the multiple Core containers and active NapCat canary with the service owner. Do not stop or alter either during preflight.
5. Confirm disk and memory capacity against the backup, image-build, and rollback requirements.
6. Confirm no migration lock or unapproved production change exists.
7. Confirm the required production environment is available through the approved operator channel without displaying sensitive values.

## Backup Plan

1. Create and verify a fresh logical production database backup using the reviewed backup procedure.
2. Verify the backup manifest and checksum before any migration.
3. Record the current web symlink target and retain its immutable release directory.
4. Retain the current Core image reference.
5. Record the Nginx configuration checksum; make an immutable backup only if a Nginx change is separately approved.
6. Verify a restore into an isolated test target according to the existing restore procedure when the change window permits.

## Build And Stage Plan

1. Build `localhost/inaba-core:t09-16e-8ad8f11` from commit `8ad8f11`; do not overwrite existing image tags.
2. Build the web release from commit `909aab6` using `WEB_BASE=/tewi/` and `VITE_API_BASE_URL=/tewi`.
3. Verify web metadata: commit `909aab6`, application base `/tewi/`, API base `/tewi`.
4. Verify hashed static assets and SPA fallback in an isolated staging location.
5. Stage, but do not switch, the proposed web release directory.
6. Verify all runtime configuration through approved secret handling; never print or store raw values in deployment logs.

## Migration Dry Check

1. Read the current Alembic revision through the approved production operator path.
2. Confirm the forward-only path from that revision to `20261008_0018` using the exact staged Core image.
3. Confirm required auth/RBAC, operations audit, Fixed QA, and graph-related relational tables are covered by the path.
4. Do not use `metadata.create_all`.
5. Prepare a restore-based rollback decision: migrations are forward-only, so database recovery requires the verified backup rather than an assumed downgrade.

## Cutover Plan

1. Obtain explicit change-window authorization after all preflight and backup gates pass.
2. Gracefully stop only the approved production Core instance after its current image is recorded.
3. Run the approved Alembic upgrade once against the production database.
4. Start the new Core image with QQ outbound disabled and without starting NapCat.
5. Verify loopback Core live and ready health before web cutover.
6. Atomically switch the web release pointer to `909aab6-admin-operations-console`.
7. Do not reload Nginx unless a separately approved configuration change is necessary. The planned web base and API base do not inherently require an Nginx change.

## Post-Deploy Validation

1. Check `/tewi/health/live`, `/tewi/health/ready`, `/tewi/`, and `/tewi/build-info.json`.
2. Confirm web metadata commit `909aab6`, `/tewi/` base, and `/tewi` API base.
3. Confirm login requests remain under `/tewi/auth/login`.
4. Confirm admin operations status is readable, non-admin access is denied, and response projections remain redacted.
5. Confirm Fixed QA behavior with approved safe test data.
6. Report graph mode accurately. No historical graph import is part of this deployment.
7. Confirm no NapCat start, QQ login, outbound QQ action, gateway, or unapproved Nginx change occurred.

## Rollback Plan

1. Return the web pointer to the recorded prior release.
2. Restore the recorded prior Core image.
3. Validate public health and login behavior after Core and web rollback.
4. If the migration causes an unacceptable regression, stop and use the verified restore procedure and fresh backup; do not improvise a downgrade.
5. Restore Nginx only if it was explicitly changed during the window.

## Authorization And Go/No-Go

Required approvals before execution:

- Production database backup completion and verification.
- Production Alembic execution.
- Core cutover.
- Web pointer change.
- Any Nginx change.
- Any persistent Neo4j deployment.
- Any NapCat, QQ, or gateway action.

No-go conditions:

- Historical export remains unavailable.
- Core ownership or the active NapCat canary is not reconciled.
- Disk or memory capacity is insufficient.
- Backup verification, current revision, migration path, or rollback artifacts fail.
- Public health is not green before or after cutover.

## Plan Result

- Current production read-only summary: PASS, with execution blockers recorded.
- Backup plan: PASS
- Database migration plan: PASS
- Web cutover plan: PASS
- Core cutover plan: PASS
- Nginx mutation required: NO, unless separately approved
- NapCat/QQ included: NO
- Rollback plan: PASS
- Validation checklist: PASS
- Authorization checklist: PASS
- Production changed: NO