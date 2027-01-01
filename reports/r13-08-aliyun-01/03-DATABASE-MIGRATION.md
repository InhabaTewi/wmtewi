# Database migration

The isolated PostgreSQL/pgvector candidate was advanced from
`20270102_0042` to `20270103_0043`. The migration chain and new managed
provider/model, routing preference, external grant and call-ledger structures
were checked against the candidate schema.

Verified in the isolated database:

- Upgrade to 0043 and repeated upgrade.
- Default routing remains `LOCAL_ONLY`; no paid provider is enabled by
  migration.
- Non-empty downgrade protection rejects data loss.
- Empty-database downgrade and re-upgrade.
- Backup of the 0043 candidate and restore into a separate temporary database;
  restored revision and pgvector `1.0.0` were checked.
- PostgreSQL concurrent-budget test was run separately and passed after the
  test's system budget was made lower than the provider budget.

No migration, backup restore or destructive test touched R13-07. The protected
R13-08 backup is maintained outside the source repository and is not included
in Git artifacts.
