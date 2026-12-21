# WMTEWI R12-C-22 GitHub Sync Report

## Repository and branch

- Repository: <https://github.com/InhabaTewi/wmtewi>
- Base: `main` at `755e1072e8e9362bc4d70f1b50d453bee30443c6`
- Development branch: `feature/wmtewi-r12c-runtime`
- Source synchronization head confirmed remotely: `a6258a3012132b1a09333055c5fc9f7a91a2d587`
- Compare page: <https://github.com/InhabaTewi/wmtewi/compare/main...feature/wmtewi-r12c-runtime>
- PR: **NOT CREATED**. The local GitHub CLI is not installed; available GitHub MCP operations are read-only; the browser session is unauthenticated. No authentication bypass or force-push was attempted.

The final report-delivery commit is separate from the source snapshot above. The final branch tip was re-queried after the report push and is recorded in the handoff summary.

## Commits

| Commit | Scope |
|---|---|
| `a75773af5ddda07d0677dbf7ff0b4599ede77449` | C20-verified Core, migrations, tests, and build inputs |
| `b5dcf5f89c265f1be4702c8fae01921b60b6b84a` | Windows Worker, model/GTE supervisors, tunnel manager, sanitized config and tests |
| `69139a7715c9ff325f579cf5b7951aa177b98e24` | GPU telemetry serialization fix and incremental journal |
| `3d039c6f2e7f8ba7574bf89d00e3988084f357a7` | Ignore local C22 runtime evidence |
| `a6258a3012132b1a09333055c5fc9f7a91a2d587` | Reproducible Docker build instructions |

All commits use the configured Git author and include the Copilot co-author trailer. The branch is based on `main`; unrelated local history was not force-merged or rewritten. `main` remained at the base SHA during the source push.

## Published scope and validation

The branch contains 203 changed files totaling 1,496,594 bytes, with path-by-path SHA-256 values in [the source manifest](./WMTEWI-R12-C-22-SOURCE-MANIFEST.json). It includes R12-C Core and migration 0036, Worker/GTE runtime source, tests, fixed UTF-8 test data, sanitized configuration templates, build inputs, and GPU telemetry changes. Existing opt-in training source is retained for compatibility; no training was run.

- Full test suite: **151 passed, 2 warnings**
- Targeted Worker/tunnel/journal/GTE/GPU tests: **27 passed**
- Python wheel: **307,112 bytes**, SHA-256 `946c71beff4d32c0dda42cc5122b7fbcf01292184f78472c3c56035038340642`
- Secret scan: **no high-confidence credential/private-key matches**; no database dumps, model-weight, key, or archive extensions in changed paths.
- Container build: **NOT_TESTED**; local Docker daemon was unavailable and Podman CLI was absent.

## Worktree protection

Migration was assembled in `D:\AIGC\wmtewi-c22-publish`, not by copying the full original worktree. The original `D:\AIGC\wmtewi` branch remains `cloud-sync-fa7221d`; its four staged C21 files match the index under configured Git clean filters, and unrelated staged, unstaged, and untracked work was left in place.

The `AliyunServer2` checkout identified a different repository (`InhabaTewi/wmtewi-private`) on `restore-pending` with an unresolved HEAD and dirty worktree. It was not used as a source or push target and was not modified.

## Remote result

The source branch was pushed normally and `git ls-remote` confirmed the remote source head. No force-push, main-branch update, author spoofing, secret upload, or PR creation occurred.
