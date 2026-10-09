# T09-20 Legacy Import Execution Report

## Source control

The selected timestamped T09-17 artifact passed every checksum before import. The import runner requires an explicit production authorization environment flag and defaults to dry-run.

## Dry-run plan

| Item | Count |
| --- | ---: |
| Character cards | 3 |
| Memory atoms | 94 |
| Sessions | 12 |
| Messages | 190 |
| Graph nodes | 128 |
| Turns, archive only | 36 |
| State profiles, archive only | 4 |
| Traces, archive only | 53 |

## Apply result

Production apply passed, including a second reapply for idempotency. Stable-ID reconciliation passed for cards, memory atoms, sessions, and messages. Neo4j graph count reconciled to `128` nodes.

Profiles, turns, and traces were not written to active runtime tables. They remain represented only by the checksum-protected migration artifact and execution accounting.

## Post-import totals

| Active table | Total |
| --- | ---: |
| Character cards | 4 |
| Memory atoms | 95 |
| Sessions | 18 |
| Messages | 208 |