# T09-13C DB pgvector Migration Verification Report

## Disposable Database

- Container image: `pgvector/pgvector:pg17`.
- Container name: `inaba-t09-13c-pgvector-test`.
- Database type: disposable local PostgreSQL with pgvector.
- PostgreSQL version: `17.11 (Debian 17.11-1.pgdg12+2)`.
- pgvector extension available: YES.
- Production DB contacted: NO.
- Secrets printed: NO.

## Migration Target

- Previous revision: `20261004_0015`.
- Head revision: `20261006_0016`.
- New revision: role column/index plus `user_management_audit_events` table and indexes.

## Fresh Migration

`FRESH_MIGRATION=PASS`

An empty local database was upgraded through the complete Alembic chain to `20261006_0016`. The `vector` extension, `users.role`, `users`, `user_password_credentials`, `auth_sessions`, and `user_management_audit_events` were verified present.

## Upgrade Migration

`UPGRADE_MIGRATION=PASS`

The database was rebuilt, upgraded to `20261004_0015`, and seeded with a legacy administrator, a legacy non-admin user, two password credential records, and one active session. After upgrading to head:

- Legacy administrator role was `admin`.
- Legacy non-admin role defaulted to `viewer`.
- Both credential rows were preserved.
- The active session row was preserved.
- The audit table was present.
- Alembic version was `20261006_0016`.

## Downgrade Policy Verification

`DOWNGRADE=PASS`

The implemented downgrade was run from head to `20261004_0015`; both `users.role` and `user_management_audit_events` were absent afterward. A subsequent upgrade restored head schema, the role column, and the audit table while preserving both credential fixtures and the active session fixture.

## Cleanup

`DISPOSABLE_DB_CLEANED=YES`

The disposable local container was removed and its absence was verified. No production service, production database, NapCat, or QQ operation was started.