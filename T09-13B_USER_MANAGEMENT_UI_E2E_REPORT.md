# T09-13B User Management UI E2E Report

`BUILT_CANDIDATE_E2E=PASS`

The rebuilt `dist` bundle was served through the loopback-only candidate preview at `/tewi/`, proxied only to a disposable isolated Core.

- Admin opened user management and created a runtime-generated `test_rbac_` viewer.
- Viewer had no user-management navigation, direct `#/users` access showed `无权限`, and create/disable/reset controls were absent.
- API denial evidence uses the passed backend RBAC tests (`403` for authenticated viewer); the browser uses UI-only denial to avoid a separate unauthenticated Playwright request context.
- Admin disabled the generated viewer and its next login failed.
- The generated viewer remains disabled as retained disposable test data and is discarded with the SQLite E2E database.
- At 390x844, user-management card layout had no body horizontal overflow.
- Trace/video output was disabled. Production DB contacted: NO. NapCat/QQ not started.

## Root Sync 2 Revalidation

- The root allowlist omission of `apps/web/scripts/candidate-preview.mjs` was corrected with the minimal loopback-only harness and its required `/tewi/` build-base configuration.
- The root production bundle, root preview proxy, and fresh disposable root Core were used for the rerun; isolated-export results were not used as final evidence.
- Root Playwright completed with `2 passed`: admin creation/disable and viewer denial coverage passed, and the `390x844` user-management layout had no body horizontal overflow.
- Trace capture was disabled. The generated viewer remains only in the disposable SQLite database and is discarded with it.