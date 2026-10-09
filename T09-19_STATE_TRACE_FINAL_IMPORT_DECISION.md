# T09-19 State and Trace Final Import Decision

## Default Production Decision

| Category | Production destination | Live import | Default |
| --- | --- | --- | --- |
| State seeds | Sanitized runtime-seed archive | NO | Archive only |
| Trace records | Checksum-protected migration archive | NO | Archive only |
| Cards | Character-card import scope | YES | Stable upsert |
| Memory atoms | Memory-atom import scope | YES | Stable UUID upsert |
| Sessions/messages/turns | `legacy:` archive session namespace | YES, non-default | Historical retrieval and audit only |
| Derived graph facts | Persistent graph store | YES after Core graph binding | Character-scoped import |

State is not written to active provider, persona, card-binding, or runtime configuration tables. Trace records are not written to live audit/debug tables because legacy actor/request ownership cannot be reconstructed faithfully. Any exception requires a separate owner approval and a new migration plan.