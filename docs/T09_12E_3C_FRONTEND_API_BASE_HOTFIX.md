# T09-12E-3C Frontend API Base Hotfix

## Root Cause

Production authentication reached the deployed static Web bundle at `/tewi/`, but the bundle had been built with an empty `VITE_API_BASE_URL`. Browser API requests therefore targeted root-level paths such as `/auth/login` instead of the Nginx-proxied `/tewi/auth/login` path. Direct Core and Nginx authentication validation already established that the production test administrator and password credential were valid; this is a frontend API-base packaging issue, not a password issue.

## Required Production Build

The Vite asset base and API base are separate and both required:

- Vite asset base: `/tewi/`
- Browser API base: `/tewi`

On Windows PowerShell, build the approved source with:

```powershell
$env:VITE_API_BASE_URL = '/tewi'
npm run build -- --base=/tewi/
Remove-Item Env:VITE_API_BASE_URL
```

Run this from `apps/web` after lint and typecheck. Keep `VITE_API_BASE_URL` unset for development so the Vite proxy continues to receive root-level development requests.

## Validation

The resulting `index.html` must reference `/tewi/assets/...`; the JavaScript bundle must contain the `/tewi` API-base literal together with `/auth/login`, producing `/tewi/auth/login` at runtime. It must not contain root `/assets/...` references, real secrets, or a favicon reference to a missing asset. Vitest runs without the production API-base environment variable so existing development proxy assertions remain valid.

## Release Boundary

The artifact is staged only at `/opt/inaba-artifacts/t09-12e-web-api-base-hotfix/`. A separate approved static release update must select the artifact, preserve Nginx API proxy routes, and then rerun authenticated browser validation. This preparation does not change cloud services, Nginx, the database, user records, passwords, or `ENABLE_DEV_AUTH`.

No password reset is needed for this API-base fix. The initial password must nevertheless be rotated through a separately approved operator procedure because it was exposed in prior chat history; no password value is recorded here.