# T09-12E-1B Web Entrypoint Static Hotfix Plan

## Scope

This is a review and artifact-preparation plan. It does not modify cloud files, Nginx, Core, the database, QQ, or NapCat. The generated static artifact must be built from the approved T09 head with `--base=/tewi/` and `VITE_API_BASE_URL=/tewi`.

## Root Cause

- The production API is healthy at `127.0.0.1:1517`.
- `/tewi/` returns a FastAPI 404 instead of the Web application.
- The candidate image has no Vite `web/dist/assets` content.
- FastAPI has no static-file or SPA mount.
- Nginx currently proxies the entire `/tewi/` prefix to FastAPI.

## Static Hosting Strategy

Prepare each reviewed release at `/opt/inaba-web/releases/<shortsha>/` and switch `/opt/inaba-web/current` to the selected release only in a separately approved cloud operation. The extracted artifact root contains `index.html` and `assets/` directly; it does not add another wrapper directory.

Nginx must serve static files from the release path while preserving API proxy ownership. `/tewi/` returns `index.html`; `/tewi/assets/*` returns the release files; non-API SPA routes fall back to `index.html`.

## API Prefixes That Must Remain Proxied

The static fallback must never capture these Core paths:

- `/tewi/health/`
- `/tewi/auth/`
- `/tewi/me`
- `/tewi/user/`
- `/tewi/admin/`
- `/tewi/channels/`
- `/tewi/openapi.json` when enabled
- `/tewi/docs` when enabled and approved

The production build uses `VITE_API_BASE_URL=/tewi`, so browser requests remain under these proxied prefixes rather than attempting root-level `/auth`, `/user`, or `/admin` requests.

The subsequent T09-12E-2B password-login implementation continues to use `/tewi/auth/login`. It must be validated with an approved password-backed identity; development login is not production authentication and is omitted from production builds.

## Static Routes

- `/tewi/assets/`
- `/tewi/index.html`
- `/tewi/`
- `/tewi/*` non-API SPA routes through an `index.html` fallback

The Vite build base must remain `/tewi/`; the emitted HTML must not contain root `/assets/` references.

## Cloud Validation Plan

During a separately approved cloud change:

1. Extract the verified artifact into a new release directory and validate file ownership/mode.
2. Verify `curl /tewi/` returns HTML.
3. Verify the referenced `/tewi/assets/...` JavaScript and CSS return 200.
4. Verify `/tewi/health/ready` remains 200.
5. Verify an authenticated admin API remains proxied without recording credentials.
6. Rerun the Windows browser validation before treating the deployment as user-facing acceptance.

## Rollback Plan

Restore the preceding reviewed Nginx configuration, remove or ignore the `/opt/inaba-web/current` symlink, and reload Nginx only after configuration validation. Core API health must remain 200. No database rollback is required because this hotfix serves static files only. If a rollback to pre-T09 application schema is ever required, use the separately approved database-restore process rather than this static-file rollback.