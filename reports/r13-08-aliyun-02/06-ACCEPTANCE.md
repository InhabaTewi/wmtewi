# R13-08 focused acceptance

## Runtime and UI

- Core live health: passed.
- Web build metadata: passed; correct full SHA, `/tewi/` base and `/tewi` API
  base.
- Database revision: passed; still `20270103_0043`.
- Admin synthetic login: passed.
- Admin external-model page: passed; the isolated `contract-model` is visible.
- Synthetic users A and B: login and personal workspace rendered; the
  external-model admin navigation was absent for both.
- Browser page errors: zero in the checked flows.
- R13-07 Core and Web checks: passed after R13-08 rollback/redeploy; Core
  returned healthy and Web reported its expected build SHA.
- The R13-08 synthetic admin/A/B passwords were rotated after accidental
  display in a tool result; new logins were verified and the protected
  credential files updated. No password is recorded here or in the workbook.

These are focused post-deployment checks, not a rerun of the prior Provider
25-item matrix. No provider configuration was changed and no inference probe
was run.

## SQLite regressions

`tests/test_personal_work.py` completed with **13 passed** under the configured
Python 3.12.16 environment. This includes the previously failing SQLite
compatibility cases. The Python-linked SQLite runtime is `3.26.0`. No system
SQLite package was changed.

The offline dependency gating regression is also covered: background work
does not claim queued work while dependencies are unavailable, and pauses
after a dependency failure rather than consuming retries.
