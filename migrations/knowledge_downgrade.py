"""Protect the legacy single-document-per-source schema without losing history."""

from collections.abc import Callable, Iterable

from alembic.runtime.migration import MigrationContext, MigrationStep, RevisionStep
from sqlalchemy import text
from sqlalchemy.engine import Connection

KNOWLEDGE_VERSION_REVISION = "20260921_0002"
DOWNGRADE_PREFLIGHT_SQL = """
DO $knowledge_downgrade$
DECLARE
    duplicate_sources bigint;
    inactive_documents bigint;
BEGIN
    IF to_regclass('knowledge_documents') IS NULL THEN
        RETURN;
    END IF;
    LOCK TABLE knowledge_documents IN SHARE ROW EXCLUSIVE MODE;
    SELECT count(*) INTO duplicate_sources
    FROM (
        SELECT source_uri FROM knowledge_documents
        GROUP BY source_uri HAVING count(*) > 1
    ) conflicts;
    SELECT count(*) INTO inactive_documents
    FROM knowledge_documents WHERE is_active = false;
    IF duplicate_sources > 0 OR inactive_documents > 0 THEN
        RAISE EXCEPTION USING
            ERRCODE = 'P0001',
            MESSAGE = 'KNOWLEDGE_DOWNGRADE_BLOCKED: legacy UNIQUE(source_uri) and missing is_active cannot preserve this data; duplicate_sources='
                || duplicate_sources::text || ', inactive_documents=' || inactive_documents::text,
            HINT = 'A separately approved retention, archive or compatibility plan is required. No document versions or identities will be discarded.';
    END IF;
END
$knowledge_downgrade$;
"""

MigrationFunction = Callable[[tuple[str, ...], MigrationContext], Iterable[MigrationStep]]


def ensure_knowledge_downgrade_safe(connection: Connection) -> None:
    connection.execute(text(DOWNGRADE_PREFLIGHT_SQL))


def with_knowledge_downgrade_preflight(migration_function: MigrationFunction) -> MigrationFunction:
    def guarded(heads: tuple[str, ...], migration_context: MigrationContext) -> Iterable[MigrationStep]:
        steps = list(migration_function(heads, migration_context))
        if any(
            isinstance(step, RevisionStep) and step.is_downgrade
            and step.revision.revision == KNOWLEDGE_VERSION_REVISION
            for step in steps
        ):
            if migration_context.connection is None:
                raise RuntimeError("Knowledge downgrade preflight requires a migration connection")
            ensure_knowledge_downgrade_safe(migration_context.connection)
        return steps

    return guarded
