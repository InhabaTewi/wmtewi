# T09-16B Admin Operations Backend API Report

## Scope

Implemented the backend-only Admin Operations API on branch
`t09-16b-admin-operations-api`, based on production-aligned commit `d4ba825`.
No frontend, deployment, production migration, Nginx, NapCat, or QQ action was
performed.

## API and Authorization

Every endpoint requires the existing `require_current_admin_user` dependency:

- `GET /admin/operations/status`
- `GET /admin/operations/napcat/status`
- `POST /admin/operations/napcat/start`
- `POST /admin/operations/napcat/stop`
- `POST /admin/operations/napcat/login-gateway/create`
- `POST /admin/operations/napcat/login-gateway/close`
- `GET /admin/operations/release/status`
- `GET /admin/operations/reports`

Write requests have a strict, extra-forbidden schema containing only an exact
confirmation phrase, a bounded request ID, and an optional bounded reason.
They do not accept commands, shell arguments, paths, URLs, environment names,
tokens, or generic action names.

## Runner Boundary

`SafeOperationsRunner` is the default production wiring. It reports an
`unavailable` state and never starts a process, invokes a command, contacts
NapCat, or performs a QQ action. Tests inject `FakeOperationsRunner` through
the FastAPI dependency override. A later deployment may replace this fixed,
allowlisted contract with a separately operated local RPC runner.

## Audit and Redaction

Migration `20261007_0017` adds the append-only
`admin_operation_audit_events` table. It records actor, fixed action, target,
result, request ID, confirmation result, redacted summary, metadata, and
timestamps, with indexes needed for review queries.

The operations service redacts sensitive keys and common secret-bearing text
before responses or audit metadata are persisted. Failed confirmation is also
audited; failed operational execution returns a generic unavailable response.

## Validation

- `PYTHONPATH=. /home/admin/miniconda3/bin/python -m pytest -q tests/test_admin_operations_api.py`: passed (2 tests).
- `PYTHONPATH=. /home/admin/miniconda3/bin/python -m alembic heads`: passed; `20261007_0017` is the sole head.
- `PYTHONPATH=. /home/admin/miniconda3/bin/python -m pytest -q --ignore=tests/test_core_only_updater.py --ignore=tests/test_deployment_assets.py`: passed, with existing PostgreSQL skips.
- Editor diagnostics for all touched Python files: no errors.

The unfiltered suite has platform/baseline failures outside this change: Core
updater tests require Git Bash, and an existing deployment-assets test lacks a
`pytest` import. The async test dependency was installed in the local Conda
environment for validation only; repository dependency declarations were not
changed.