# T09-11F-1 Search Gateway / Evidence Cache Backend

F-1 adds an admin-only, mock-only Search Gateway. It preserves legacy search mode semantics without calling Tavily, SearXNG, crawlers, Workers, or external HTTP services.

The independent cache/document/evidence/source/task tables are intentionally separate from Knowledge/pgvector. Query values are validated for secret-like material, reduced to hash plus bounded preview, and evidence exposes only masked URLs, hashes, bounded snippets, source names, timestamps, and scores.

The API provides query, cache, evidence list/detail, source list, crawl-task list, and run-due dry-run routes. Sources and tasks are read-only; dry-run neither starts work nor mutates task state. F-2 consumes these safe projections in the admin Search Console and validates them with Playwright. External adapters, source/task mutation, exports, and Dialogue Debug evidence preview remain deferred.