# T09-13D Backend Suite Bisection Report

| Test group | Result | Duration | Last test / finding | Failure summary | RBAC-related |
| --- | --- | --- | --- | --- | --- |
| Collection | PASS | 1.29s | 273 collected | None | NO |
| Deployment assets + dialogue + providers + failover | FAIL | 5.19s | `test_production_scripts_are_shell_valid_and_never_prune_or_remove_volumes` | WindowsPath passed to WSL `bash` | NO |
| Core updater fixture | TIMEOUT | 60s faulthandler | `test_apply_mutates_only_explicit_target_and_never_postgres_or_protected` | fake POSIX helper invoked WSL descendant process | NO |
| Inference job service | FAIL then FIXED | isolated | `test_expired_claim_cannot_complete_and_can_be_cleaned_up` | cleanup compared wall-clock `updated_at` rather than terminal event time | NO |
| RBAC + production auth regression | PASS | focused | 9 tests | None | YES |
| Full backend suite | PASS | completed | exit code 0 | Linux updater fixtures and no-URL PostgreSQL tests skipped by policy | YES |

`STALLED_TEST_CANDIDATE=tests/test_core_only_updater.py::test_apply_mutates_only_explicit_target_and_never_postgres_or_protected`

Windows policy: Linux deployment updater contract tests are explicitly skipped only on Windows because their POSIX fake-command fixture can delegate descendants to WSL. Linux CI continues to execute them. RBAC tests are not skipped.