# WMTEWI R12-C Desktop 02 — Rollback

## Runtime cleanup

The E2E API, Vite server, and synthetic WinForms window were local test processes only. Stop only their recorded PIDs if they are still running; do not stop processes by name:

```powershell
Stop-Process -Id 44848   # local Desktop Agent API
Stop-Process -Id 39412   # local Vite server
Stop-Process -Id 6556    # synthetic WinForms test window
```

Verify each PID is the expected process before stopping it if this report is reused later; PIDs can be recycled. Remove only the named `wmtewi-desktop02-*` startup logs in `%TEMP%` after the processes exit.

## Source rollback

Desktop 02 changes are on `feature/wmtewi-r12c-desktop-agent` and are not pushed. Preserve the branch and evidence by default. If rollback is explicitly required after the local commit is created, use a normal `git revert <desktop-02-commit>` from this branch rather than rewriting history. Do not reset or clean other worktrees.

## Keep

- Keep the ACL-protected model key and local audit traces.
- Keep `reports/r12-c-desktop-02/candidate-runs.json` as synthetic test evidence unless the owner explicitly requests removal.
- Do not alter C20, production, Worker identity, model service configuration, or GitHub history during rollback.
