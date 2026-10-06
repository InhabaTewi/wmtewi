# T09-13A RBAC Design

## Roles

| Role | Permissions |
| --- | --- |
| admin | User management, audit access, all workspaces, controlled dangerous operations. |
| operator | Main workspace, Dialogue Lab, QQ read-only status, configuration read. |
| editor | Configuration editing and memory query; no user management or sensitive raw debug. |
| viewer | Read-only workspace/config summaries and memory query results. |

## User-management API Matrix

| API | admin | operator/editor/viewer |
| --- | --- | --- |
| `GET /admin/users` | allowed | 403 |
| `POST /admin/users` | allowed | 403 |
| role/status/reset mutations | allowed with confirmation/audit | 403 |

## High-risk and Audit Policy

- Role demotion and disable require explicit confirmation and cannot remove the final active admin.
- Disable revokes active sessions; reset can revoke sessions and defaults to doing so.
- Audit captures actor, target, operation and non-sensitive state only. It never records a password, password hash, token, cookie, or session value.
- API authorization is authoritative; UI visibility is only a usability layer.