# T09-11 Capability Parity Principles

The legacy Dialogue Lab is a capability baseline, not an implementation template. T09-11 delivers capability parity plus an architecture upgrade: legacy user tasks remain visible in the capability registry, while PostgreSQL/pgvector, owner-scoped sessions, Admin authorization, Provider fallback, Worker state, QQ channel deduplication, and safe projections remain authoritative.

- APIs may be renamed, aggregated, or split when that better fits the current Admin and user-token boundaries.
- UI may be redesigned, but every legacy user task must map to a new entry or an explicit staged capability.
- JSON/data-file primary storage, Flask/Jinja pages, and legacy secret persistence are not adopted.
- Prompts, provider keys, service/channel/NapCat tokens, database URLs, raw request payloads, and raw traces remain redacted.
- Destructive actions require administrator authorization, confirmation, an audit record, and backend/frontend tests before enablement.
- Frontend/E2E validation is part of parity: capability state, permission denial, planned operations, and safe debug paths are testable.