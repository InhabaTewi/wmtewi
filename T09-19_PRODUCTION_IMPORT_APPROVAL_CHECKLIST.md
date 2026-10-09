# T09-19 Production Import Approval Checklist

All boxes require an accountable human approver, timestamp, and change reference before production execution.

- [ ] Approve fresh DB backup.
- [ ] Approve backup checksum verification.
- [ ] Approve production schema migration to the staging-proven target revision.
- [ ] Approve managed Neo4j service binding.
- [ ] Approve production import transaction.
- [ ] Approve graph facts import.
- [ ] Approve state archive only.
- [ ] Approve traces archive only.
- [ ] Approve post-import verification.
- [ ] Approve rollback decision process.

## Execution Record

| Gate | Approver | Timestamp | Change reference | Result |
| --- | --- | --- | --- | --- |
| Fresh backup and checksum |  |  |  |  |
| Production schema migration |  |  |  |  |
| Managed Neo4j binding |  |  |  |  |
| Import transaction |  |  |  |  |
| Graph verification |  |  |  |  |
| Post-import verification |  |  |  |  |
| Rollback decision, if used |  |  |  |  |