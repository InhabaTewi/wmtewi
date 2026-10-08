# T09-17 Persistent Graph Rehearsal Report

The rehearsal script starts a disposable Neo4j container on a loopback random port with an isolated data directory and a temporary root-only credential file. It imports only `graph_memory.json` produced by the sanitized exporter.

| Gate | Result |
| --- | --- |
| Derived legacy graph import | PASS |
| Neo4j query | PASS |
| Core runtime graph injection | PASS |
| Dialogue Debug graph-memory context | PASS |
| Graph source marker | PASS (`graph_memory`) |
| Core process restart persistence | PASS |
| Neo4j restart persistence | PASS |
| Fixed QA priority integration test | PASS |
| Production changes | NO |

Native legacy Graphiti was not independently exported because no safe managed graph source was discovered in the approved legacy data directory. The migration artifact derives graph facts from sanitized memory atoms and conversation messages.