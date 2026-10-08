# T09-17 Legacy Data Source Audit

## Scope

The exporter reads only `/proj/qqbot/qqBot/data/dialogue`. It does not read legacy configuration, databases, credential stores, browser state, or deployment files.

| Source | Count | Handling |
| --- | ---: | --- |
| `cards.json` | 3 | Normalized character-card artifact |
| `state.json` | 4 scopes | Sanitized runtime-seed/profile archive |
| `memory/atoms.json` | 94 | Portable memory JSONL and graph-fact candidates |
| `sessions.json` | 8 | Normalized session records plus embedded messages |
| `memory/dialogue_turns.jsonl` | 36 | Normalized turns and role-mapped messages |
| `logs/dialogue_trace.jsonl` | 10 | Sanitized migration archive |
| `logs/memory_trace.jsonl` | 29 | Sanitized migration archive |
| `logs/search_trace.jsonl` | 4 | Sanitized migration archive |
| `logs/state_trace.jsonl` | 10 | Sanitized migration archive |
| Native legacy Graphiti export | 0 discovered | No managed config or graph service was opened; graph facts are derived from sanitized atoms/messages |

## Safety Result

- Read mode: filesystem only.
- Credential-like keys are recursively removed. Connection-like string values are redacted.
- QQ/group/user identifiers are retained as authorized migration identifiers.
- Production database, Core, Web, Nginx, NapCat, and QQ were not changed.