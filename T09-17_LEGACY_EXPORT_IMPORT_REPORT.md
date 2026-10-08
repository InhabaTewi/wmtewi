# T09-17 Legacy Export and Import Report

## Export

The read-only exporter is `scripts/t09_17_legacy_dry_run.py`. It emits a timestamped directory under `/mnt/data/inaba-t09-16e/export/t09-17/` containing cards, profiles, memory, sessions, messages, turns, traces, graph artifact, warnings, provenance, and `checksums.sha256`.

Latest verified run:

- Cards: 3
- State profiles: 4
- Memory atoms: 94
- Sessions: 12 (eight source sessions plus four turn-only archive sessions)
- Messages: 190
- Turns: 36
- Traces archived: 53
- Warnings: 0
- Checksum verification: PASS

## Import

`packages.legacy_importer` supplies a default dry-run and an explicit apply API requiring a caller-provided SQLAlchemy session and optional graph store. `scripts/t09_17_disposable_import_rehearsal.py` applies the sanitized export twice to temporary SQLite.

Result: PASS. Counts after the second apply remained 3 cards, 94 atoms, 8 sessions, and 190 messages.

State and traces are deliberately retained as portable checksum-protected archives. This avoids overwriting active runtime configuration and avoids fabricating live audit ownership for legacy trace data.