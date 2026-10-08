# T09-17 Production Import Readiness

## Status

`NOT_READY_FOR_PRODUCTION_IMPORT`

## Evidence Complete

- Sanitized read-only export and checksums pass.
- Disposable SQL import and idempotent repeat apply pass.
- Disposable persistent Neo4j rehearsal, Core restart, and Neo4j restart pass.
- Dialogue Debug graph source and Fixed QA priority checks pass.

## Production Gates Still Required

1. Deploy and validate a persistent production Neo4j service without changing public traffic.
2. Create a production-specific importer invocation with an explicit target transaction, backup checkpoint, and rollback procedure.
3. Obtain a final source-to-target ownership decision for archived state and traces.
4. Run the importer against an isolated PostgreSQL staging clone before any production write.
5. Verify production health and graph readiness before and after a future controlled import.

No production import, Core switch, Web switch, Nginx change, NapCat change, QQ login, or QQ message was performed by T09-17.