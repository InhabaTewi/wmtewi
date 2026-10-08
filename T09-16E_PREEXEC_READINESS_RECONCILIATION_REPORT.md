# T09-16E Pre-Execution Readiness Reconciliation

## Read-Only Inventory

### Core Runtime

- Running Core containers: `inaba-core-prod-failover` on loopback port 1516, `inaba-core` on loopback port 1515, and `inaba-core-t09-auth-prod` on loopback port 1517.
- Stopped Core containers: five retained candidate or rollback containers were observed.
- Active Core ownership is ambiguous because three Core containers are running concurrently.
- Candidate image is present: `localhost/inaba-core:t09-16-admin-ops-b3bc318`.
- Rollback Core images are present, including the current running image references and retained rollback-tagged images.

### NapCat Runtime

- Active container: `inaba-napcat-canary-login`, loopback-only port 16099.
- No start, stop, restart, login, or outbound action was performed.
- The active canary requires service-owner reconciliation before a deployment window.

### Web Runtime

- Current web pointer: `43a9746-dialogue-lab-rolecard`.
- Eleven retained web releases are available for rollback selection.
- Public live and ready endpoints returned HTTP 200 during the prior read-only plan inventory.

## Capacity

- Root filesystem: 80 GiB total, approximately 5.3 GiB available, 94% used.
- Available memory: approximately 3.5 GiB; no swap configured.
- Container images: approximately 32.87 GiB, with no reported reclaimable image space.
- Local volumes: approximately 18.53 GiB, with a reported reclaimable amount that requires owner review before any action.
- Logs: approximately 4.5 GiB.
- Web releases: approximately 3.5 MiB.
- Backup directory: approximately 716 KiB.

Minimum recommended capacity before execution:

- At least 15 GiB free disk after a fresh backup and staged image/release artifacts.
- At least 4 GiB available memory before starting the replacement Core.

Cleanup recommendations: YES. Do not execute them without separate authorization.

1. Identify the owner and retention policy for the active Core containers before removing any stopped candidates.
2. Review large local volumes with the database owner; do not prune volumes automatically.
3. Review log retention with the platform owner.
4. Review stale candidate images and stopped Core containers after confirming rollback retention requirements.
5. Re-measure capacity after approved cleanup and before any deployment window.

## Backup Feasibility

- Backup directory exists.
- Existing manifests, checksums, and a prior database dump are present.
- The reviewed backup and verification scripts exist.
- Core rollback images and web rollback releases exist.
- Fresh backup feasibility: FAIL until the approved operator runs the backup preflight against current production data and confirms capacity.
- No backup was executed in this reconciliation.

## Operator Approval Checklist

- [ ] Approve production database backup execution.
- [ ] Approve production Alembic migration to `20261008_0018`.
- [ ] Approve Core image build and stage.
- [ ] Approve Core cutover.
- [ ] Approve web release stage.
- [ ] Approve web symlink cutover.
- [ ] Confirm Nginx mutation is not required.
- [ ] Confirm NapCat and QQ remain excluded.
- [ ] Confirm historical graph export remains excluded.
- [ ] Confirm no persistent Neo4j production deployment is included.
- [ ] Confirm active Core and NapCat ownership/reconciliation.
- [ ] Confirm capacity remediation and fresh backup verification.

## Go/No-Go

GO requires resolved active-container ownership, sufficient capacity, verified fresh backup and rollback artifacts, and every approval above.

Current decision: **NO-GO**.

Blocking issues:

1. Active Core container ownership is ambiguous.
2. Active NapCat canary has not been reconciled with the service owner.
3. Disk capacity is below the recommended deployment threshold.
4. Available memory is below the recommended deployment threshold.
5. A fresh production backup and verification have not been authorized or completed.
6. Execution approvals are not complete.

## Safety Statement

- Production changed: NO
- Production database changed: NO
- Production Core changed: NO
- Production web changed: NO
- Nginx changed: NO
- Real NapCat started: NO
- QQ login: NO
- Real QQ message: NO