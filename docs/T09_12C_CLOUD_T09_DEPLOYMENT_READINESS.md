# T09-12C-0 Cloud T09 Deployment Readiness

## Scope

This document prepares an isolated cloud staging dry run for the latest T09 source. It does not deploy, upload a secret, modify a cloud service, alter Nginx, apply a production migration, start NapCat, or connect to QQ.

## Current Cloud Production State

The T09-12B read-only audit reported:

- Production active Core is healthy.
- The rollback Core is healthy.
- Nginx is unchanged.
- The production database is unchanged.
- The QQ Channel endpoint is absent.
- QQ outbound is disabled or unknown.
- A dedicated NapCat runtime is absent.
- HTTPS is not enabled.

## Why Real QQ Login Is Blocked

Real QQ login canary work is paused because the active Core does not include the current QQ route, the production database does not contain the T09 `channel_events` and deduplication migrations, no dedicated NapCat runtime exists, and public ingress is HTTP only. A real webhook token must never be transported through the current public HTTP path.

## Staging Dry-Run Target

The next permitted operation is an isolated, loopback-only T09 staging Core with:

- A temporary isolated PostgreSQL instance with pgvector, never the production database.
- Alembic migration from the isolated database baseline to the latest source head.
- A dummy `QQ_CHANNEL_TOKEN` sourced only in the operator environment.
- `QQ_OUTBOUND_ENABLED=false`, which selects noop outbound behavior.
- No Nginx route, public listener, real QQ account, real NapCat runtime, or production connection.
- A dummy fixture `POST` to the internal QQ route to verify route/auth/dedup/noop persistence.

The staging dry run must use a separate database name, network, data volume, and runtime identifier. It must collect only redacted health, migration revision, fixture result, session/trace/event identifiers, deduplication result, and cleanup outcome.

## Production Work Deferred

Any production deployment requires a production backup, a reviewed blue-green image, a migration plan from `20260925_0006` to the latest head, a tested rollback plan, an approved Nginx route switch, canary tests, and a real NapCat runtime. None of those actions are authorized by T09-12C-0.

## Acceptance Gates

The staging dry run is ready only after package SHA256 verification, isolated database confirmation, migration success, loopback health/readiness, dummy-token fixture authorization, noop outbound verification, event deduplication verification, cleanup verification, and a clean secret scan. A successful staging dry run is not real QQ acceptance.