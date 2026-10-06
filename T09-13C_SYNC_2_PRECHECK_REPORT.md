# T09-13C Sync 2 Precheck Report

## File Comparison

- Isolated validated source contained `.build-4777431/apps/web/scripts/candidate-preview.mjs`.
- Root `apps/web/scripts/candidate-preview.mjs` was absent before this sync.
- The harness imports only Node built-in modules (`node:fs`, `node:http`, and `node:path`); it has no local helper dependencies.

## Safety Review

- The harness serves a supplied local `dist` directory and proxies selected `/tewi/` API roots to a supplied Core origin.
- It defaults to `http://127.0.0.1:1517` and refuses to bind to any host other than `127.0.0.1`.
- It contains no credential material, production database configuration, root-only environment contents, NapCat startup, QQ login, or QQ messaging behavior.

## Required Companion

`apps/web/vite.config.ts` also required the existing `VITE_APP_BASE` option from the validated source. Without it, the root bundle emitted absolute `/assets/` paths and could not be served under `/tewi/`. This is a build-time configuration dependency of the root candidate bundle, not a generated artifact.