# T09-18 State and Trace Ownership Decision

| Data category | Recommended destination | Live table import | Reason | Risk | Rollback | Owner approval required | Default recommendation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Character state with an explicit current profile mapping | Versioned runtime-seed review queue, then a named profile revision | DEFER | Legacy state may carry assumptions that conflict with active provider/card bindings | Overwrites or silently changes runtime behavior | Revert the created profile revision; do not mutate active settings in place | Dialogue/runtime owner | Import only reviewed, explicitly mapped seeds |
| Unmapped or historical state | Sanitized profile artifact archive | NO | No safe target schema guarantees equivalent semantics | Misleading operational state | Delete only the new archive reference; retain source artifact | Dialogue/runtime owner | Archive only |
| Conversation turns/messages | Imported legacy namespace sessions plus archive/summary retrieval | YES, scoped | Preserves historical audit/retrieval without injecting messages into live default prompt context | Context pollution if made default history | Delete `legacy:` sessions and stable migrated message IDs | Conversation/history owner | Import as non-default archive history |
| Dialogue, memory, search, and state traces | Checksum-protected migration archive | NO | Existing live audit tables require live actor/request ownership that legacy traces cannot faithfully provide | Fabricated audit provenance | Remove archive index; retain source export | Audit/compliance owner | Archive only |
| Derived graph facts | Candidate/persistent graph namespace for the character | DEFER for production, PASS for staging | Staging validated; production adoption needs managed Core configuration change | Retrieval changes if graph becomes active | Disable graph backend configuration; retain graph data for inspection | Graph/runtime owner | Promote only with Core change window |

## Default Decision

State is not imported into active runtime tables by default. Traces are never imported into live runtime or audit tables by default. Messages are retained under the `legacy:` session namespace and must not become default prompt history without a conversation-owner decision.