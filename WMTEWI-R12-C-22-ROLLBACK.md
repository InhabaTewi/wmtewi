# WMTEWI R12-C-22 Rollback

## Runtime and data

This task did not deploy an image, alter the active Core, migrate or write the active database, issue credentials, or change a shared tunnel. The active C20 Core remains on `localhost/wmtewi-r12c20-c19-authfix:20261221`; health/live/ready returned 200. The database remains at `20261221_0036`, and the verified Job/Trace/knowledge counts are recorded in the integration report.

The only live fault injection was against a separately created loopback SSH test tunnel. Its recovery completed, and its listener and owned processes were verified closed. No runtime rollback is required.

## GitHub source branch

No shared history was rewritten. If the published source or documentation must later be withdrawn, use a new change that reverts the specific C22 commits in reverse order and push normally. Do not reset, clean, force-push, delete historical images, or alter `main`. The original Windows worktree and its staged changes remain untouched.

## Untested recovery limits

This document is not evidence of an application-level C15 rollback or safe C15 scheduled cleanup on schema 0036. Those checks remain NOT_TESTED and must use a separate, verified restore database before any future staging rollback decision.
