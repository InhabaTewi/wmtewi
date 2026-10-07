# T09-16B-0 Production-Aligned Core Source Gate Report

## Decision

**SOURCE_ALIGNED_WITH_PRODUCTION=YES**

This gate uses the isolated worktree `/opt/inaba-t09-16/source` on branch `t09-16b-admin-operations-api`, based on commit `d4ba825` (`base: 72f1220 source bundle`). This is intentionally separate from `/opt/inaba-t09-15/source` and excludes its T09-15 Web-only frontend integration commits.

The preferred artifact path and separate user-RBAC worktree were unavailable on the current execution host. The selected base is nevertheless provenance-linked to the requested 72f1220 bundle and was verified for the required production-aligned source features below. No image-only material or M01 baseline was used.

## Source Verification

| Requirement | Result | Source evidence |
| --- | --- | --- |
| RBAC role model | PASS | `User.role` and role mapping in `packages/persistence/models.py` and `apps/control_api/main.py`. |
| Admin permission check | PASS | `require_current_admin_user` in `apps/control_api/dependencies.py`. |
| Admin user-management API | PASS | `/admin/users` create/list/role/status/password-reset routes in `apps/control_api/main.py`. |
| Active-admin protection | PASS | User-management logic counts active admin-role users before deactivation/demotion. |
| User role mapping | PASS | `admin`, `operator`, `editor`, and `viewer` role mapping with server-side permissions. |
| User management audit | PASS | `UserManagementAuditEvent` plus audited user-management tests. |
| Alembic revision | PASS | `migrations/versions/20261006_0016_user_management_rbac.py`. |
| Production-compatible health/configuration | PASS | `/health/live`, `/health/ready`, readiness report, and provider-mode configuration are present. |

## Audit Reuse Decision

**DB migration required: YES**

`UserManagementAuditEvent` records actor, user target, action, metadata, and timestamp, but requires a user target and does not have operations result, request ID, confirmation-match, or dedicated redacted output-summary fields. `MemoryWorkspaceAuditEvent` has some of those attributes but is semantically tied to memory records.

T09-16B must add a forward-only `operations_audit_events` migration unless a production-aligned generic operations-audit table is discovered before implementation. The new table must contain an opaque ID, actor user foreign key, fixed action name, non-sensitive target class, request ID, result, confirmation-match boolean, reason-presence indicator, redacted output summary, optional gateway expiry metadata, and timestamp. It must not store phrases, passwords, tokens, cookies, sessions, QQ/group identifiers, QR data, raw environment values, or raw command output.

## Minimum T09-16B API Plan

All endpoints use the existing admin dependency and return `401` when unauthenticated and `403` for non-admin users:

| Endpoint | Contract |
| --- | --- |
| `GET /admin/operations/status` | Secret-free aggregate status. |
| `GET /admin/operations/napcat/status` | Canary, binding, callback, and QQ boolean status only. |
| `POST /admin/operations/napcat/start` | Fixed allowlisted action; confirmation phrase, reason, rate limit, audit required. |
| `POST /admin/operations/napcat/stop` | Fixed allowlisted action; confirmation phrase, reason, rate limit, audit required. |
| `POST /admin/operations/napcat/login-gateway/create` | Fixed gateway-manager action; confirmation phrase, reason, rate limit, audit required. |
| `POST /admin/operations/napcat/login-gateway/close` | Fixed gateway-manager action; confirmation phrase, reason, audit required. |
| `GET /admin/operations/release/status` | Current release, build commit, and retained rollback summaries only. |
| `GET /admin/operations/reports` | Public-safe, secret-scanned report metadata and summaries only. |

The API must not accept arbitrary command, path, environment-variable, URL, token, or shell input. It calls a fixed operations-runner contract only, and every POST returns a redacted status DTO.

## T09-16B Preconditions

1. Preserve this source/base isolation; do not merge T09-15 frontend work into it.
2. Reconfirm production Core image/source correspondence before candidate deployment.
3. Implement an independently deployed fixed operations runner rather than host control in Core.
4. Add the operations audit migration and focused tests before frontend work.
5. Keep QQ outbound disabled by default; do not add a message-send API.

## Result

```text
T09-16B-0 PRODUCTION-ALIGNED CORE SOURCE GATE READY

Production-aligned source found: YES
Source path: /opt/inaba-t09-16/source
Base commit: d4ba825
M01 baseline used: NO
RBAC present: YES
Admin user management present: YES
Audit abstraction present: YES
Alembic 20261006_0016 present: YES
DB migration required: YES
Operations API implementation branch: t09-16b-admin-operations-api
Ready for T09-16B backend implementation: YES

Production changed: NO
Core changed: NO
DB changed: NO
Nginx changed: NO
NapCat started: NO
QQ login: NO
Real QQ message: NO

Blocking issues:
The production-aligned source-to-running-image correspondence must be reconfirmed immediately before a candidate or production deployment. This source gate did not access production runtime.
```