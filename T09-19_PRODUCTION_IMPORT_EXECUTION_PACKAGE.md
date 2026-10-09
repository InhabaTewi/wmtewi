# T09-19 Production Import Execution Package

## Decision

`NOT_READY_FOR_PRODUCTION_IMPORT_EXECUTION`

The technical execution package is complete, but the read-only production preflight found that the live database revision is behind the staging-proven target. No live import is authorized or performed by this package.

## What Is Ready

- Managed Neo4j binding plan with data-disk storage, loopback-only binding, root-only password file, future restart policy, Core configuration concepts, health checks, and rollback path.
- Fresh-backup preflight helper that checks backup integrity, production revision/count baseline, candidate graph containment, and public readiness without importing data.
- Transaction order, idempotency rules, post-import checks, failure handling, and a non-destructive rollback decision tree.
- Final default ownership policy: state archive only and trace archive only.
- Schema compatibility gate: production must be migrated from observed revision `20261006_0016` to target `20261008_0018` in an approved change window.

## Next Authorized Flow

1. Complete [T09-19_PRODUCTION_IMPORT_APPROVAL_CHECKLIST.md](T09-19_PRODUCTION_IMPORT_APPROVAL_CHECKLIST.md).
2. Create and verify a fresh backup.
3. Approve and run the production schema migration to the staging-proven target, then rerun preflight.
4. Run `scripts/t09_19_production_import_preflight.sh --backup <fresh-backup-directory>`.
5. Promote the candidate Neo4j only under the approved managed Core binding change.
6. Execute the approved transaction plan and record post-import evidence.

## No Production Change in This Package

- Production DB: NO.
- Production Core/Web/Nginx: NO.
- NapCat and QQ login/outbound: NO.
- Candidate Neo4j and staging clone remain isolated loopback-only validation services.