# T09-16E Pre-Execution Blocker Clearance Plan

## Scope and Safety

This is a read-only reconciliation and approval plan for `LOCAL_CLOUD_MODE`.

- No container was stopped, started, restarted, removed, or pruned.
- No image, volume, log, release, backup, configuration, database, Core, web, or Nginx file was changed.
- No NapCat WebUI was accessed; no QQ login or outbound activity occurred.
- No environment file, secret, full connection string, token, cookie, session, account identifier, or private key was read or included.

## 1. Core Container Ownership

Nginx routes the public `/tewi` entry to loopback port `1517`. The Core on that port returned `200` from both direct live and ready health endpoints. This identifies the currently routed Core, but does not authorize changes to any other running service.

| Container | Image tag | Created / runtime | Loopback port | Health | Nginx/current entry use | Classification | Latest observed log | Deletion recommendation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `inaba-core-t09-auth-prod` | `user-rbac-72f1220` | 2026-10-07 / running about 2 days | 1517 | live 200; ready 200 | Yes | `ACTIVE_PRODUCTION_CORE` | 2026-10-09 | No; retain as active runtime |
| `inaba-core` | `6526779` | 2026-10-02 / running about 6 days | 1515 | live 200; ready 503 | No current route observed | `DO_NOT_TOUCH_WITHOUT_OWNER_CONFIRMATION` | 2026-10-09 | No; owner must classify |
| `inaba-core-prod-failover` | `277fda1` | 2026-09-26 / running about 12 days | 1516 | live 200; ready 503 | No current route observed | `DO_NOT_TOUCH_WITHOUT_OWNER_CONFIRMATION` | 2026-10-09 | No; owner must classify failover role |
| `inaba-core-t09-candidate` | `t09-prod-6c80f0d` | 2026-10-04 / exited about 4 days | 1517 | Not running | No | `STALE_OR_UNKNOWN_CORE` | 2026-10-04 | Candidate only after owner confirms rollback not required |
| `inaba-core-t09-auth-prod-pre-debug-fk` | `t09-prod-auth-9698b40` | 2026-10-04 / exited about 4 days | 1517 | Not running | No | `STALE_OR_UNKNOWN_CORE` | 2026-10-04 | Candidate only after owner confirms rollback not required |
| `inaba-core-t09-auth-prod-rollback-g0e-retry` | `debug-fk-hotfix-2cc466d` | 2026-10-04 / exited about 3 days | 1517 | Not running | No | `STALE_OR_UNKNOWN_CORE` | 2026-10-05 | Retain until approved rollback policy permits removal |
| `inaba-core-t09-rollback-candidate` | `t09-rollback-compatible-2cc466d` | 2026-10-04 / exited about 4 days | 1522 | Not running | No | `STALE_OR_UNKNOWN_CORE` | 2026-10-04 | Retain until approved rollback policy permits removal |
| `inaba-core-t09-auth-prod-rollback-20261006T181831Z` | `qq-token-readiness-fix-2030bd7` | 2026-10-05 / exited about 2 days | 1517 | Not running | No | `STALE_OR_UNKNOWN_CORE` | 2026-10-07 | Retain until approved rollback policy permits removal |

All observed Core containers have only about 12 bytes of writable-layer data. Removing stopped containers alone would provide no meaningful capacity recovery; their referenced images remain subject to rollback retention and shared-layer accounting.

## 2. NapCat Canary Ownership

| Container | Image tag | Running time | Bound port | Safe endpoint result | Loopback-only | Recent activity evidence | Classification |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `inaba-napcat-canary-login` | `v4.18.28-f0599fb-qq3.2.32-amd64` | about 29 hours | 127.0.0.1:16099 | `/health` 404; `/status` 404 | Yes | Container log driver is `none`; no readable container log exists | Active canary; `DO_NOT_TOUCH_WITHOUT_OWNER_CONFIRMATION` |

Owner confirmation required: **YES**.

No safe health/status endpoint was exposed at the probed non-WebUI paths. This is not a reason to access the WebUI or initiate any QQ action.

## 3. Capacity Release Candidates

The values below are planning estimates. Image tag sizes are logical image sizes and may share layers; they must not be added together as a promised physical recovery amount. No candidate is approved for removal by this report.

| Item/category | Safe path or name | Estimated reclaimable size | Risk | Requires approval | Recommended action | Rollback impact |
| --- | --- | ---: | --- | --- | --- | --- |
| Stopped Core containers | Five stopped `inaba-core-*` containers | approximately 0 GiB writable data | Medium | Yes | Confirm each rollback role, then remove only approved stopped containers | May remove rollback launch definitions |
| Dangling images | Three untagged images | approximately 0.36 GiB logical | Medium | Yes | Inspect image ancestry and owner before removal | Could remove an unlabelled rollback dependency |
| Historical Core image tags | Older non-active `inaba-core` tags | approximately 4 GiB logical, non-additive | High | Yes | Establish retained image set, then delete only approved superseded tags | Direct rollback loss if retained image is removed |
| Candidate Core image | `t09-16-admin-ops-b3bc318` | approximately 0.23 GiB logical | High | Yes | Retain until T09-16E disposition is complete | Removes validated candidate image availability |
| Web releases | `/opt/inaba-web/releases` | approximately 0.004 GiB total | High | Yes | Retain current plus explicitly approved rollback set | Direct web rollback loss |
| Deployment artifacts | `/opt/inaba-artifacts` | approximately 1.2 GiB | High | Yes | Apply artifact retention review; protect current validation/build evidence | May remove reproduction or release evidence |
| System journal logs | `/var/log/journal` | approximately 4.0 GiB | Medium | Yes | Apply platform-approved journal retention/vacuum policy | Reduces incident-history retention |
| Other system logs | `/var/log` excluding journal | approximately 0.4 GiB | Medium | Yes | Apply platform-approved rotation/retention policy | Reduces diagnostic history |
| Backup artifacts | `/opt/inaba-backups` | approximately 0.001 GiB | High | Yes | Do not delete during this window; evaluate backup retention separately | Removes recovery evidence |

Identified capacity-candidate pool: approximately **5.6 GiB** from journal, artifacts, and dangling images before any Core image retention decision. It is not sufficient by itself to meet the recommended target and is not approved for cleanup.

## 4. Recommended Thresholds

| Measure | Recommended threshold | Current observation | Meets threshold | Minimum additional capacity | Recommended capacity release |
| --- | ---: | ---: | --- | ---: | ---: |
| Free disk before deployment | 15 GiB | approximately 5.3 GiB | No | approximately 9.7 GiB | approximately 12 GiB, yielding operational buffer above the minimum |
| Available memory before replacement Core | 4 GiB | approximately 3.5 GiB; no swap | No | approximately 0.5 GiB | At least 1 GiB additional available memory or a lower validated operating threshold |
| Backup free space | current DB dump size + current knowledge-source size + 128 MiB | Not measured in this plan | No | Unknown until approved preflight | Include in the 15 GiB disk gate before backup |
| Image build/stage space | at least 2 GiB additional temporary space | Candidate image is about 0.23 GiB; build overhead not measured | No | Unknown until build plan is approved | Reserve within the 12 GiB release recommendation |
| Migration and log headroom | at least 2 GiB after backup and staging | 5.3 GiB free total | No | Included in disk deficit | Reserve within the 12 GiB release recommendation |

## 5. Fresh Backup Verification Plan

Do not run this section until the backup authorization is checked and disk capacity meets the preflight gate.

1. Confirm the backup destination has the computed required capacity before execution.
2. Run the approved backup wrapper using the production-managed environment file without printing it:

   ```bash
   BACKUP_DIR=<approved-backup-directory> \
     /opt/inaba-t09-16b2/source/scripts/backup.sh
   ```

3. Record only the generated backup identifier, file size, checksum status, and Alembic revision in the change record.
4. Verify the backup without printing credentials or connection strings:

   ```bash
   BACKUP_DIR=<approved-backup-directory> \
     /opt/inaba-t09-16b2/source/scripts/verify_backup.sh <backup-identifier>
   ```

5. Optional restore drill: use an isolated, disposable destination and the approved restore wrapper. Never restore over the active production database.

   ```bash
   RESTORE_ID=<backup-identifier> \
     RESTORE_TARGET=<isolated-disposable-target> \
     /opt/inaba-t09-16b2/source/scripts/restore.sh
   ```

6. Rollback decision point: do not begin migration or Core/Web cutover unless backup verification passes and the approved rollback image and web release are explicitly pinned in the change record.

## 6. Owner Approval Checklist

| Required confirmation | Owner decision |
| --- | --- |
| Confirm `inaba-core-t09-auth-prod` is the active production Core | [ ] Approved |
| Classify `inaba-core` and `inaba-core-prod-failover` and confirm whether they must remain running | [ ] Approved |
| Identify which stopped Core containers may be removed | [ ] Approved |
| Identify which old Core image tags may be deleted after shared-layer review | [ ] Approved |
| Confirm whether the NapCat canary remains in place | [ ] Approved |
| Identify the minimum retained web release set and which releases may be removed | [ ] Approved |
| Authorize fresh production backup and verification | [ ] Approved |
| Authorize production Alembic migration to `20261008_0018` | [ ] Approved |
| Authorize Core cutover | [ ] Approved |
| Authorize web stage and symlink cutover | [ ] Approved |
| Confirm Nginx mutation is not required | [ ] Approved |
| Confirm NapCat/QQ, historical graph export, and persistent production Neo4j remain excluded | [ ] Approved |

## Decision

Current status: **NO-GO**.

Cleanup execution may proceed only after all applicable owner approvals are captured, an exact retention set is documented, and the operation is performed under a separately authorized change. T09-16E execution remains blocked until capacity and fresh verified backup gates pass.

## Safety Result

- Production changed: NO
- Containers changed: NO
- Files deleted: NO
- Nginx changed: NO
- NapCat changed: NO
- QQ login: NO
- QQ message: NO