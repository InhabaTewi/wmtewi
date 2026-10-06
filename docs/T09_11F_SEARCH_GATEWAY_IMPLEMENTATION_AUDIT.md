# T09-11F Search Gateway Implementation Audit

## Current State

The pre-F-1 Core had no Search Gateway service, Search API, or `search_cache`, `search_documents`, `search_evidence`, `search_sources`, or `search_crawl_tasks` tables. The repository contains `docs/reference/legacy_dialogue_lab_technical_spec.md`; the referenced `legacy_qqbot_search_gateway_readonly_audit.md` was not present in this workspace.

## Boundary

Knowledge uses `knowledge_documents`, chunks, and pgvector embeddings for curated retrieval. Search Gateway has separate cache/evidence/source/task tables and persists only masked URLs, hashes, bounded previews, and safe metadata. F-1 does not write Search results to Knowledge and Dialogue Debug evidence preview remains F-5 work.

## Legacy Assessment

The legacy mode names, cache/document/evidence/source/task separation, evidence scoring, and due-task concept migrate directly as semantics. Authorization, projection DTOs, secret references, PostgreSQL migration, and safe validation must be redone for the Core. Source/task mutations, external providers/crawlers, exports, and browser workflows remain deferred.

## Migration Decision

F-1 requires `20261004_0014_search_gateway_evidence_cache` because no equivalent persistence exists. The legacy SQLite `search.db` cannot be copied: it has no Core ownership/admin boundary, no Alembic history, and its storage policy is not a safe PostgreSQL projection contract.