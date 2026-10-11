# T09-22D Core Image Build Fix Report

## Scope

This task repaired and validated the Core image build only. No production Core or Web cutover, database migration, database change, Nginx change, Windows worker start, model training, NapCat action, or QQ action was performed.

## Original Blocker

The standard Core Dockerfile installs all Python dependencies during the image build. The build stalled in the dependency-install layer while downloading public packages and did not produce the target image. Disk capacity remained available and no persistent build process remained after the aborted attempt.

## Fix

A runtime-base Dockerfile now derives from the current stable Core image, which already contains the approved dependency layer. It copies the application, package, migration, configuration, and Alembic source into the image with the existing non-root ownership. It does not use a source mount and does not execute a network dependency install during the rebuild.

## Image Result

- Image tag: `localhost/inaba-core:t09-22d-a2b3244-local-model-console`
- Image build: PASS.
- Image inspect and Python import smoke: PASS.
- Existing Core images and rollback artifacts: retained.

## Candidate Smoke

A disposable, isolated SQLite candidate ran the new image with no production database or external worker connection.

- Live health: PASS.
- Local-model routes: PASS.
- Draft dataset validation API: PASS.
- Unauthenticated denial and non-admin denial: PASS.
- Ready health: not applicable to the isolated SQLite candidate. The application's production readiness contract requires PostgreSQL vector support, current Alembic state, an active persona, and provider health checks. These dependencies are intentionally unavailable in the offline disposable candidate. The active production environment remains ready from the prior preflight.

## Safety and Next Step

- Production changed: NO.
- Production database changed: NO.
- Production Core changed: NO.
- Production Web changed: NO.
- Windows worker touched: NO.
- Training executed: NO.
- Nginx, NapCat, and QQ actions: NO.

The verified target image is ready for a subsequent T09-22D deployment rerun. That rerun must retain the deployment-aware preflight and perform post-cutover production readiness validation before declaring success.
