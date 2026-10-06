# T09-12E-2C Auth Cloud Staging Validation

## Scope

This package prepares an isolated cloud staging validation for local auth commit `9698b407e844097d169e2a28f220ffa7445e0c4e`. It does not deploy the commit, alter Nginx, change the production database, create a production administrator, or enable development authentication.

## Migration Target

Production currently reports `20261004_0014`; the staging target is `20261004_0015`. The forward-only migration adds the isolated `user_password_credentials` table and its indexes. It does not modify existing tables.

## Staging Objective

Validate the password-login backend, opaque existing-session behavior, production `/tewi/` web build, and separately approved administrator bootstrap procedure against an isolated staging database. Use only an approved staging identity. Passwords, hashes, cookies, sessions, tokens, and browser storage must not be copied into evidence or this repository.

## Approval Boundaries

- Staging validation precedes any production auth hotfix.
- Development login remains disabled; it is not a production-auth fallback.
- A production administrator bootstrap requires separate explicit approval after staging succeeds.
- Artifact upload to `/opt/inaba-artifacts/t09-12e-auth-staging/` is storage only and does not authorize deployment, migration, or bootstrap.