# T09-13D Backend Suite Stabilization Report

## Root Cause and Fixes

The stall was reproduced with faulthandler. The active test was the Core-only updater apply contract test, blocked in `subprocess.run` while its POSIX fake `podman`/`curl` helpers crossed the Git Bash and WSL process boundary on Windows.

- Shell syntax validation now invokes the installed Git Bash executable directly, not the WindowsApps WSL shim.
- Updater helper subprocesses have a 30-second bound.
- The Linux-only updater fixture module is explicitly skipped on Windows. This does not skip any RBAC test and remains runnable in Linux CI.
- A separate deterministic inference-job test failure was fixed: cleanup now compares a job's terminal completion/failure timestamp before falling back to `updated_at`.

## Final Backend Result

`BACKEND_SUITE=PASS`

The full suite completed with exit code 0 using no `DATABASE_URL` or `POSTGRES_INTEGRATION_URL`. PostgreSQL integration tests without a dedicated test URL and Linux updater-fixture tests on Windows were skipped by explicit policy. The saved suite output is `.build-4777431/.local/T09-13D_BACKEND_FULL_SUITE_TIMEOUT_LOG.txt`.

Focused verification after the cleanup repair passed 11 tests: inference-job service, user management, and production-auth regression.

## Safety

- Production DB contacted: NO.
- Secrets printed: NO.
- Production deployed: NO.
- NapCat started: NO.
- QQ login: NO.

## Remaining Gates

Built-bundle RBAC E2E, 390px review, secret-leakage review, and final T09-13C reporting remain required before commit or candidate preview readiness.