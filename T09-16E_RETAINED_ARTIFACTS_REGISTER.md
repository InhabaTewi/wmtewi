# T09-16E Retained Artifacts Register

## Run Rule

All listed artifacts are retained during this run. No cleanup action was executed.

| Item | Type | Status | Reason retained | Possible redundancy | Owner status | Future cleanup recommendation | Rollback relevance | Action this run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `inaba-core-t09-auth-prod` | Core container | Active; Nginx-routed loopback 1517 | Current production entry | None assumed | Known production role | Retain until a separate approved rollback window closes | Active production baseline | RETAINED |
| `inaba-core` | Core container | Running; not currently routed | Runtime purpose not confirmed | Unknown | Owner confirmation required | Classify before any maintenance action | Possible service or rollback role | RETAINED |
| `inaba-core-prod-failover` | Core container | Running; not currently routed | Failover purpose not confirmed | Unknown | Owner confirmation required | Classify before any maintenance action | Possible failover role | RETAINED |
| Active NapCat canary | Integration container | Running; loopback-only | Explicitly excluded from this execution | Unknown | Owner confirmation required | Review only in a separate service-owner change | Canary/integration reference | RETAINED |
| Older Core images | Image set | Present | Required for conservative rollback | Some tags may be superseded | Retention decision pending | Define exact retained set in a separate approval | Core rollback availability | RETAINED |
| Existing Web releases | Release set | Present | Current and historical rollback releases | Some releases may be superseded | Retention decision pending | Define minimum rollback set in a separate approval | Web rollback availability | RETAINED |
| Existing backup artifacts | Backup set | Present | Recovery evidence | Not evaluated in this run | Backup owner review pending | Use a separate retention policy change | Recovery reference | RETAINED |
| Fresh T09-16E backup | Data-disk backup | Verified | Migration prerequisite and recovery point | None | Current execution artifact | Retain through completion of a separately approved rollout | Pre-migration recovery point | RETAINED |

## Safety Result

- Old containers removed: NO
- Old images removed: NO
- Old Web releases removed: NO
- Old backups removed: NO
- NapCat action: NONE