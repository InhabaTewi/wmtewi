# T09-17 Legacy Dry-Run Report

## Commands Validated

- `scripts/t09_17_legacy_dry_run.py`
- `scripts/t09_17_disposable_import_rehearsal.py`
- `scripts/t09_17_persistent_graph_rehearsal.py`

## Results

| Gate | Result |
| --- | --- |
| Legacy source normalization | PASS |
| Cards and atoms export | PASS |
| Sessions/messages/turns export | PASS |
| Trace archive strategy | PASS |
| Checksum manifest | PASS |
| Disposable SQL dry-run | PASS |
| Disposable SQL apply and repeat apply | PASS |
| Production changes | NO |

The export has no warnings for the audited source set. Re-running creates a new timestamped artifact directory; individual target records use stable identifiers for idempotent import.