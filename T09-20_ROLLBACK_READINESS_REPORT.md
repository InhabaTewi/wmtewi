# T09-20 Rollback Readiness Report

## Recovery assets retained

- Verified pre-change backup `20261009-030051` remains on the data disk.
- The previous Core image remains present.
- The pre-graph Core environment snapshot remains root-readable only.
- The previous web release, existing Core rollback container/image, and managed Neo4j data directory were not deleted.

## Core rollback procedure

1. Stop and remove only the replacement Core container.
2. Recreate it using the retained previous Core image, original root-only environment snapshot, same `inaba_internal` network, and the existing `127.0.0.1:1517` binding.
3. Confirm public live and ready endpoints return success before considering any database action.

## Data rollback boundary

Do not restore database data automatically. If restoration is authorized, use the verified backup and follow the established restore procedure. The deployed legacy importer is stable-ID upsert based, so a reapply is idempotent; it is not a destructive undo mechanism.