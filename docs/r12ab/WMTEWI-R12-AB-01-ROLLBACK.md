# WMTEWI R12-AB-01 Rollback

## Current state

This work is an isolated source branch. No source was deployed, no active C20
database was migrated, and no production service or QQ connection was used.
The R12-C runtime version was not inspected or changed during this task.

## Source rollback

Keep the original Windows worktree unchanged. If this feature branch must be
withdrawn after commit, create a normal revert commit for the R12-AB-01 source
commit; do not reset or rewrite a shared branch. If the branch has not been
pushed, it can remain local until review.

## Database rollback

Migration `20261222_0037` adds `external_message_id` and its unique index.
Although a downgrade exists, dropping that column discards delivery receipts.
Do not run it on an active database after any Outbox row has recorded an external
message ID. Before any future deployment, take and independently verify a full
database backup. If rollback is needed after real delivery receipts exist,
restore the verified backup or deploy code compatible with the new column; do
not perform an unreviewed destructive downgrade.

The only migration check in this task used a disposable SQLite database with
synthetic data. No active database was changed.

## Delivery rollback

Candidate selection is not delivery. A final human confirmation creates an
Outbox item. A known `failed` item can be retried only when no external message
ID exists; an `unknown` result is deliberately not retryable because delivery
may already have occurred. Real transport adapters must query or reconcile
delivery state before any retry strategy is expanded.

No automatic sending, production Persona activation, or training path was
enabled in this task.
