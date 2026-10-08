# T09-17 Legacy Field Mapping

| Legacy material | Normalized artifact | Disposable target | Policy |
| --- | --- | --- | --- |
| Card identity and prompt fields | `cards.json` | `character_cards` | Upsert by `card_id`; imported as draft |
| State by scope | `profiles.json` | Migration runtime-seed archive | Do not overwrite active provider or persona configuration |
| Memory atom | `memory.jsonl` | `memory_atoms` | Stable UUIDv5 from legacy identifier; upsert by UUID |
| Session | `sessions.jsonl` | `sessions` | `legacy:<session_id>` prevents collision with live sessions |
| Embedded session message / dialogue turn | `messages.jsonl` and `turns.jsonl` | `messages` | Role map: human/user to user, bot/assistant to assistant, system to system |
| Trace files | `traces.jsonl` | Checksum-protected migration archive | Not inserted into live audit tables because no compatible target ownership/actor semantics exist |
| Memory and message facts | `graph_memory.json` | Persistent Neo4j GraphMemory | Character node with deterministic memory/event nodes and relations |

## Idempotency

- Card: target `card_id`.
- Memory: deterministic UUIDv5.
- Session: `legacy:` namespace.
- Message: deterministic UUIDv5 of session, legacy record, and role.
- Graph: repository replaces only the selected character graph during artifact import.

## Safety Boundaries

- Empty or credential-like message text is skipped with a warning.
- Bad individual records do not stop the export.
- State and traces remain archives until a production schema owner explicitly accepts them.