export type SearchMode = 'quick_search' | 'fresh_news' | 'official_lookup' | 'deep_research'

export type SearchEvidence = {
  id: string
  title: string
  url_hash: string
  url_masked: string
  source_name: string
  published_at: string | null
  fetched_at: string
  snippet: string
  content_hash: string
  credibility_score: number
  freshness_score: number
  relevance_score: number
  quality_score: number
}

export type SearchQueryPayload = { query: string; mode: SearchMode; use_cache: boolean }
export type SearchQueryResult = { query_preview: string; mode: SearchMode; cached: boolean; cache_key: string; query_hash: string; redaction_applied: boolean; evidence: SearchEvidence[] }
export type SearchCacheEntry = { id: string; cache_key: string; query_hash: string; query_preview: string; mode: SearchMode; evidence_ids: string[]; cached_at: string; expires_at: string | null }
export type SearchSource = { id: string; name: string; source_type: string; url_masked: string; enabled: boolean; has_secret_reference: boolean; schedule_config: Record<string, unknown> }
export type SearchCrawlTask = { id: string; source_id: string | null; mode: string; status: string; scheduled_at: string; started_at: string | null; finished_at: string | null; last_error: string | null; result_summary: Record<string, unknown> }
export type SearchCrawlDryRun = { would_run_count: number; sample_tasks: SearchCrawlTask[]; external_network_disabled: boolean; state_mutated: boolean }