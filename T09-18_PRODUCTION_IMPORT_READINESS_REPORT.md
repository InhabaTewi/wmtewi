# T09-18 Production Import Readiness Report

## Decision

`NOT_READY_FOR_PRODUCTION_IMPORT`

All technical preflight rehearsals pass, but production import remains intentionally blocked until controlled adoption decisions are made.

## Passed Technical Gates

- Persistent loopback-only Neo4j candidate on the data disk, including restart persistence.
- Production-style Core graph runtime configuration against the candidate service.
- Verified-backup PostgreSQL staging clone, upgraded to current schema head.
- Legacy importer dry-run, apply, and idempotent reapply.
- Counts: 3 cards, 94 atoms, 12 sessions, 190 messages, 36 turns, 53 trace archives, 128 graph nodes.
- Dialogue Debug graph context and Fixed QA priority.
- Export checksums, Python tests, and credential leakage scan.

## Remaining Production Gates

1. Graph/runtime owner approval for adding the candidate Neo4j configuration to the managed live Core environment.
2. Dialogue/runtime owner approval for any reviewed state seed; default remains archive only.
3. Audit owner approval for traces; default remains archive only.
4. A scheduled production import transaction with fresh backup, live health baseline, and rollback approval.
5. Post-import verification against the intended Core release without changing Nginx, Web, NapCat, or QQ behavior.

## Change Boundary

- Production DB changed: NO.
- Production Core changed: NO.
- Production Web changed: NO.
- Nginx changed: NO.
- NapCat changed: NO.
- QQ login/message: NO.
- Candidate Neo4j and staging PostgreSQL clone: created as isolated loopback-only services on the production host.