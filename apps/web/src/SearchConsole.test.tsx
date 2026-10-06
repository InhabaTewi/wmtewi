import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { SearchEvidence } from './api'
import { EvidenceDetail, SearchConsole } from './SearchConsole'

const evidence: SearchEvidence = {
  id: 'evidence-safe', title: 'Safe evidence', url_hash: 'url-hash', url_masked: 'https://mock.search.invalid/official_lookup/safe', source_name: 'deterministic-mock', published_at: null, fetched_at: '2026-10-04T00:00:00Z', snippet: 'Safe deterministic snippet.', content_hash: 'content-hash', credibility_score: 0.8, freshness_score: 0.7, relevance_score: 0.9, quality_score: 0.8,
}

describe('SearchConsole', () => {
  it('renders the bounded query form, all modes, dry-run control, and disabled external-network notice', () => {
    const markup = renderToStaticMarkup(<SearchConsole api={{ listSearchCache: async () => [], listSearchEvidence: async () => [], listSearchSources: async () => [], listSearchCrawlTasks: async () => [] } as never} />)
    expect(markup).toContain('Search query text')
    for (const mode of ['quick_search', 'fresh_news', 'official_lookup', 'deep_research']) expect(markup).toContain(mode)
    expect(markup).toContain('External network disabled in T09-11F-2')
    expect(markup).toContain('Edit sources — planned F-3')
    expect(markup).toContain('Edit crawl tasks — planned F-3')
    expect(markup).toContain('Run due dry-run')
  })

  it('renders only the supplied masked evidence detail fields', () => {
    const markup = renderToStaticMarkup(<EvidenceDetail item={evidence} />)
    expect(markup).toContain(evidence.url_masked)
    expect(markup).toContain('Content hash: content-hash')
    expect(markup).not.toContain('api_key')
    expect(markup).not.toContain('Authorization')
    expect(markup).not.toContain('DATABASE_URL')
  })
})