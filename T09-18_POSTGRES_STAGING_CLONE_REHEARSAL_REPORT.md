# T09-18 PostgreSQL Staging-Clone Rehearsal Report

## Clone Source and Isolation

The staging clone was restored from the checksum-verified T09-16E backup to a dedicated PostgreSQL container with its own data-disk directory and loopback-only listener. The clone was upgraded to Alembic head before import. The live production `inaba-postgres` container was not contacted or changed.

## Rehearsal Result

| Check | Result |
| --- | --- |
| Backup checksum | PASS |
| Isolated clone restore | PASS |
| Schema migration to head | PASS |
| Import dry-run | PASS |
| Import apply | PASS |
| Repeat apply / idempotency | PASS |
| Cards | 3 PASS |
| Memory atoms | 94 PASS |
| Sessions | 12 PASS |
| Messages | 190 PASS |
| Turns | 36 archived and queryable through artifact PASS |
| Traces | 53 checksum-protected archive PASS |
| Candidate graph nodes | 128 PASS |
| Dialogue Debug graph context | PASS |
| Fixed QA priority | PASS |

## State and Trace Handling

Four state/profile seeds remain sanitized artifacts, not live runtime configuration. Traces remain archives. This protects current active configuration and audit semantics while retaining replay evidence.

Production database changed: NO. Production Core/Web/Nginx/NapCat/QQ changed: NO.