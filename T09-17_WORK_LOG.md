# T09-17 Work Log

## Authorization

The operator delegated approval decisions for this migration work. Execution remains gate-driven: an isolated dry-run must pass before any production import is considered.

## Completed Before This Log

- T09-17 migration design created and validated.
- Frontend administrator route restoration committed as `ee8f71c`.
- Persistent graph runtime implementation committed as `85e50e9`.
- No production migration, Core/Web cutover, production graph service deployment, or legacy data import has occurred.

## Current Phase

Implement and run a read-only legacy export plus isolated normalization dry-run. The run must:

1. Read only designated legacy Inaba data files.
2. Exclude credential-like fields and values recursively.
3. Write sanitized artifacts, checksums, counts, and provenance to the data disk.
4. Avoid production database, Core, Web, Nginx, NapCat, and QQ changes.
5. Stop before any production import if a target importer or durable target prerequisite is absent.

## Decision Log

| Decision | Result | Reason |
| --- | --- | --- |
| Begin T09-17 dry-run implementation | Approved | Design is complete and operator delegated approval authority |
| Production import | Deferred | Requires successful isolated dry-run and persistent production graph service |
| Cards and memory normalization dry-run | PASS | Three cards and 94 memory records normalized; zero records skipped; checksum manifest verified |
| Full legacy exporter | PASS | Cards, state, atoms, sessions, turns, traces, derived graph, provenance, and checksums produced |
| Disposable SQL importer | PASS | Rehearsed twice against temporary SQLite with stable upserts |
| Trace import | Archive PASS | Sanitized checksum-protected archive retained; no compatible live audit ownership mapping exists |
| Persistent graph rehearsal | PASS | Derived graph imported to isolated Neo4j; Core and Neo4j restart persistence verified |
| Dialogue Debug graph validation | PASS | Context projected with `graph_memory` source marker |
| Fixed QA priority | PASS | Existing disposable Neo4j integration test passed |
| Turn-only session normalization | PASS | Four deterministic archive sessions added for turns absent from legacy session registry; PostgreSQL foreign-key rehearsal passes |
| Production import | Deferred | Production Neo4j and PostgreSQL staging-clone gates remain incomplete |

## Dry-Run Evidence

- Artifact root: `/mnt/data/inaba-t09-16e/export/t09-17/` with a timestamped run directory.
- Generated artifacts: sanitized cards, portable memory JSONL, provenance manifest, and checksum manifest.
- Production database, Core, Web, Nginx, NapCat, and QQ state changed: NO.
- Full dry-run: 3 cards, 4 state profiles, 94 memory atoms, 12 normalized sessions, 190 messages, 36 turns, and 53 trace archives; zero warnings.
