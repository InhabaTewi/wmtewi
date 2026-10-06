# T09-12C Migration Gap from Production

## Source of Truth

Production is currently at `20260925_0006`. The following chain was obtained from `alembic history` on branch `t09-productization` at T09-12C-0 preparation time. Production has not applied any migration below.

| From | To | Alembic description |
| --- | --- | --- |
| `20260925_0006` | `20261002_0007` | Add user and session ownership foundation. |
| `20261002_0007` | `20261002_0008` | Add user admin flag for admin console. |
| `20261002_0008` | `20261002_0009` | Add QQ channel event deduplication. |
| `20261002_0009` | `20261002_0010` | Add QQ outbound delivery state. |
| `20261002_0010` | `20261003_0011` | Add character cards, revisions, and scope bindings. |
| `20261003_0011` | `20261003_0012` | Add shared provider configuration. |
| `20261003_0012` | `20261003_0013` | Add memory workspace edit audit. |
| `20261003_0013` | `20261003_0014` | Add Dialogue Debug session audit. |
| `20261003_0014` | `20261004_0014` | Add Search Gateway evidence cache. |

## Required Safety Boundary

The T09 staging dry run must apply this chain only to an isolated temporary PostgreSQL/pgvector database. It must never test against or modify the production database. Before any separately approved production deployment, operators must create and verify a database backup and execute a reviewed migration/rollback plan.

## Staging Verification

Record the isolated database identifier in the private operator record, run `alembic upgrade head` only with that isolated database URL, and confirm the resulting revision is `20261004_0014`. Do not put a database URL, password, backup location, or production identifier in this repository.