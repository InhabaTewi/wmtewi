# T09-12E-2B Production Auth Implementation Audit

## Scope

This milestone is a local implementation only. It does not create a cloud user, alter a production database, apply an Nginx change, enable development authentication, or deploy a frontend artifact.

## Implemented Controls

- `user_password_credentials` is separate from `users` and contains one password credential per user.
- Passwords use salted PBKDF2-HMAC-SHA256 with 210,000 iterations. Plaintext passwords and password hashes are never returned by API DTOs.
- `POST /auth/login` accepts username/email plus password and returns the existing opaque bearer session. Only the SHA-256 token hash is persisted for that session.
- Unknown users, incorrect passwords, inactive users, and disabled credentials return the same `401 Invalid credentials` response.
- `/me`, logout, administrator checks, service-token separation, and QQ-token separation retain their existing validation paths.
- Production builds expose username/email plus password login. Password state is cleared after each request and is never written to localStorage.

## Validation

- Focused backend tests cover hashing, malformed hashes, password login, hash-only persisted sessions, logout, failure equivalence, disabled credentials, admin/user/service boundaries, and bootstrap dry-run/update behavior.
- Local Playwright uses an isolated SQLite database and test-only identities. It validates administrator login, ordinary-user denial, logout, safe failure, password-field clearing, and a 390px viewport.

## Deferred

Production test-account provisioning remains planned for T09-12E-2D. Any production bootstrap requires approved identity, operator review, an explicit CLI invocation, and a separate deployment/change approval.