# T09-13A Auth and User Model Audit

## Current Support

- `users` has UUID identity, username/email, display name, active flag, legacy `is_admin`, and timestamps.
- `user_password_credentials` stores PBKDF2 hashes only, lock state, password-change flag, and credential disable state.
- `auth_sessions` stores only token hashes, expiry, revocation, and last-use metadata.
- `/auth/login`, `/me`, `/auth/logout`, and `require_current_admin_user` already exist.
- Existing admin APIs use the legacy boolean admin check. No role field, permission list, user-management mutation API, or user-management audit log existed before this work.

## Gaps and Risk

- A forward migration is required for a durable role field and audit table.
- Frontend-only hiding is insufficient; all user-management mutations must retain admin authorization server-side.
- Session revocation is required on disable and role change. Password reset should revoke sessions by default.
- The last active administrator must never be demoted or disabled.

## Recommended Implementation

Retain `is_admin` for compatibility, add a constrained `role` field, map legacy admins to `admin`, and introduce a dedicated user-management audit table that never stores a password or hash. Use shared role/permission helpers and a single admin-only mutation surface.