# T09-16E Cleanup Approval Sheet

## Purpose

This sheet records decisions required before any separately authorized capacity action. It does not authorize or perform cleanup.

Current deployment status: **NO-GO**.

## Current Capacity Position

| Measure | Current | Required | Result |
| --- | ---: | ---: | --- |
| Free disk | about 5.3 GiB | 15 GiB | Below target |
| Minimum additional disk to free | about 9.7 GiB | N/A | Required before deployment |
| Candidate reclaimable pool | about 5.6 GiB | N/A | Not approved; not guaranteed physical recovery |
| Available memory | about 3.5 GiB | 4 GiB | Below target |

The identified candidate pool is approximately 5.6 GiB before any image retention decision. Even if all of it were approved and physically reclaimed, it would not reach the 15 GiB free-disk target. Additional capacity action is required, such as approved disk expansion, retention-managed system-log reduction, transfer of old artifacts, or removal of further confirmed-unused images or releases.

## Protected Runtime and Approval Items

| Category | Item | Current status | Estimated reclaimable size | Risk level | Proposed action | Requires owner approval | Approval result | Rollback impact | Notes |
| --- | --- | --- | ---: | --- | --- | --- | --- | --- | --- |
| Production Core | `inaba-core-t09-auth-prod` | Active production Core; Nginx-routed loopback 1517 | 0 GiB | Critical | Protect; do not clean | Yes | PENDING | Loss of active production service | Current public entry dependency |
| Non-routed Core | `inaba-core` | Running; loopback 1515; owner role unknown | 0 GiB | High | Obtain owner classification before any action | Yes | PENDING | Possible failover or retained service role | Must not infer stale status from lack of current route |
| Non-routed Core | `inaba-core-prod-failover` | Running; loopback 1516; owner role unknown | 0 GiB | Critical | Obtain owner classification before any action | Yes | PENDING | Possible active failover role | Must not infer stale status from lack of current route |
| NapCat canary | Active canary container | Running; loopback-only; owner confirmation required | 0 GiB | Critical | Protect; no action unless service owner approves a separate change | Yes | PENDING | May affect integration/canary readiness | Do not access WebUI or initiate messaging activity |
| Stopped Core containers | Five stopped candidate or rollback containers | Retained; rollback role not yet confirmed | About 0 GiB writable data | High | Confirm each role and removal eligibility | Yes | PENDING | May remove a rollback launch definition | Container removal alone is not a capacity solution |
| Dangling images | Three untagged images | Ownership and ancestry not confirmed | About 0.36 GiB logical | Medium | Review ancestry, then approve individual removal only | Yes | PENDING | Could remove an unlabelled rollback dependency | Logical image size may not equal physical recovery |
| Historical Core images | Older non-active Core image tags | Retention set not defined | About 4 GiB logical, non-additive | High | Define and retain exact rollback set before considering removal | Yes | PENDING | Direct loss of rollback option | Shared layers make recovery estimate uncertain |
| Candidate Core image | Validated T09-16 candidate image | Retained for current readiness work | About 0.23 GiB logical | High | Retain until T09-16E is concluded | Yes | PENDING | Removes validated candidate availability | Not a current cleanup candidate |
| Web releases | `/opt/inaba-web/releases` | Current release plus rollback releases retained | About 0.004 GiB total | High | Keep current and owner-approved rollback set | Yes | PENDING | Direct web rollback loss | Size is negligible for the disk target |
| Deployment artifacts | `/opt/inaba-artifacts` | Historical build and validation artifacts | About 1.2 GiB | High | Apply owner-approved retention and transfer policy | Yes | PENDING | May remove reproduction or release evidence | Prefer transfer to approved archival storage |
| System journal | `/var/log/journal` | Historical system logs | About 4.0 GiB | Medium | Apply platform-approved journal retention policy | Yes | PENDING | Reduces incident-history retention | Largest identified non-image candidate |
| Other system logs | `/var/log` excluding journal | Rotated diagnostic logs | About 0.4 GiB | Medium | Apply platform-approved log rotation policy | Yes | PENDING | Reduces diagnostic history | Do not delete logs ad hoc |
| Backup artifacts | `/opt/inaba-backups` | Existing recovery material | About 0.001 GiB | High | Protect during this work; review under separate backup-retention change | Yes | PENDING | Removes recovery evidence | Not a cleanup candidate for this window |

## Required Capacity Decision

At least one additional capacity path must be approved because the candidate pool cannot meet the deployment target alone.

| Option | Required owner decision | Approval result |
| --- | --- | --- |
| Disk expansion | Confirm target capacity and maintenance window | PENDING |
| Larger log-retention action | Confirm approved journal and system-log retention policy | PENDING |
| Artifact transfer | Confirm archival destination and retention evidence | PENDING |
| Additional image/release review | Confirm exact retained rollback set and removable items | PENDING |
| Backup execution | Approve fresh backup and verification after capacity gate passes | PENDING |

## Preconditions for Any Cleanup Execution

1. Record named owner approvals for every approved row above.
2. Record the exact retained Core images, web releases, backup artifacts, and running containers.
3. Re-check free disk and available memory after the approved action.
4. Confirm a fresh backup can be created and verified before migration or cutover.
5. Execute no action that changes the production Core, web release pointer, Nginx, NapCat, or QQ state under this approval sheet.

## Safety Result

- Production changed: NO
- Containers changed: NO
- Files deleted: NO
- Nginx changed: NO
- NapCat changed: NO
- QQ login: NO
- QQ message: NO

## Decision

Ready for cleanup execution: **NO, pending explicit approvals**.

Ready for T09-16E execution: **NO**.