import { useEffect, useState } from 'react'
import type { ApiClient, SearchCacheEntry, SearchCrawlDryRun, SearchCrawlTask, SearchEvidence, SearchMode, SearchQueryResult, SearchSource } from './api'

const MODES: SearchMode[] = ['quick_search', 'fresh_news', 'official_lookup', 'deep_research']

function safeError(): string { return '检索请求被拒绝。请使用安全的查询后重试。' }
function displayDate(value: string | null): string { return value ? new Date(value).toLocaleString() : '不可用' }
function truncate(value: string, limit = 180): string { return value.length <= limit ? value : `${value.slice(0, limit - 3)}...` }
function objectSummary(value: Record<string, unknown>): string { return Object.entries(value).map(([key, item]) => `${key}: ${String(item)}`).join(', ') || 'None' }

export function SearchConsole({ api }: { api: ApiClient }) {
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<SearchMode>('quick_search')
  const [useCache, setUseCache] = useState(true)
  const [result, setResult] = useState<SearchQueryResult | null>(null)
  const [evidence, setEvidence] = useState<SearchEvidence[]>([])
  const [selected, setSelected] = useState<SearchEvidence | null>(null)
  const [cache, setCache] = useState<SearchCacheEntry[]>([])
  const [sources, setSources] = useState<SearchSource[]>([])
  const [tasks, setTasks] = useState<SearchCrawlTask[]>([])
  const [dryRun, setDryRun] = useState<SearchCrawlDryRun | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')

  const load = async () => {
    const [nextCache, nextEvidence, nextSources, nextTasks] = await Promise.all([api.listSearchCache(), api.listSearchEvidence(), api.listSearchSources(), api.listSearchCrawlTasks()])
    setCache(nextCache); setEvidence(nextEvidence); setSources(nextSources); setTasks(nextTasks)
  }

  useEffect(() => { void load().catch(() => setError('搜索控制台数据加载失败。')) }, [api])

  const runSearch = async () => {
    const safeQuery = query.trim()
    if (!safeQuery) { setError('请输入查询内容。'); return }
    setBusy(true); setError(''); setStatus(''); setQuery('')
    try {
      const next = await api.runSearchQuery({ query: safeQuery, mode, use_cache: useCache })
      setResult(next); setEvidence(next.evidence); setSelected(null); setStatus('确定性检索已完成。'); await load()
    } catch { setError(safeError()) } finally { setBusy(false) }
  }

  const selectEvidence = async (item: SearchEvidence) => {
    setBusy(true); setError('')
    try { setSelected(await api.getSearchEvidenceDetail(item.id)) } catch { setError('证据详情加载失败。') } finally { setBusy(false) }
  }

  const runDryRun = async () => {
    setBusy(true); setError(''); setStatus('')
    try { setDryRun(await api.runDueCrawlTasksDryRun()); setStatus('待执行任务演练已完成。') } catch { setError('待执行任务演练未完成。') } finally { setBusy(false) }
  }

  return <section className="search-console" aria-label="搜索控制台">
    <div><p className="eyebrow">仅管理员 · 仅模拟</p><h3>搜索控制台</h3><p>T09-11F-2 已禁用外部网络。结果为确定性的安全证据投影。</p></div>
    {error && <p role="alert" className="error-banner">{error}</p>}
    {status && <p role="status" className="debug-status">{status}</p>}
    <section aria-label="搜索查询" className="search-query"><h4>搜索查询</h4><label>查询<textarea aria-label="搜索查询内容" value={query} onChange={event => setQuery(event.target.value)} maxLength={512} placeholder="输入安全的搜索查询" disabled={busy} /></label><span className="status-copy">{query.length}/512 个字符</span><label>模式<select aria-label="搜索模式" value={mode} onChange={event => setMode(event.target.value as SearchMode)} disabled={busy}>{MODES.map(item => <option key={item} value={item}>{item}</option>)}</select></label><label className="debug-checkbox"><input aria-label="使用搜索缓存" type="checkbox" checked={useCache} onChange={event => setUseCache(event.target.checked)} />使用缓存</label><button type="button" onClick={() => void runSearch()} disabled={busy || !query.trim()}>{busy ? '正在检索...' : '开始检索'}</button></section>
    {result && <section className="search-status" aria-label="Search status"><strong>{result.cached ? 'Cache hit' : 'Fresh deterministic result'}</strong><span>Mode: {result.mode}</span><span>Redaction applied: {String(result.redaction_applied)}</span><span>Query preview: {result.query_preview}</span></section>}
    <div className="search-grid"><section aria-label="证据结果" className="search-pane"><h4>证据结果</h4>{evidence.length === 0 ? <p className="status-copy">暂时没有可用证据。</p> : evidence.map(item => <button type="button" className="evidence-row" key={item.id} onClick={() => void selectEvidence(item)}><strong>{item.title}</strong><span>{item.url_masked}</span><span>{item.source_name}</span><span>{truncate(item.snippet)}</span><span>质量：{item.quality_score.toFixed(2)}</span></button>)}</section><EvidenceDetail item={selected} /></div>
    <div className="search-grid"><section aria-label="Search cache" className="search-pane"><h4>Cache</h4>{cache.length === 0 ? <p className="status-copy">No cached search summaries.</p> : cache.map(item => <div className="safe-row" key={item.id}><strong>{item.mode}</strong><span>Preview: {item.query_preview}</span><span>Evidence: {item.evidence_ids.length}</span><span>Cached: {displayDate(item.cached_at)}</span><span>Key: {item.cache_key}</span></div>)}</section><section aria-label="Search sources" className="search-pane"><h4>Search Sources</h4>{sources.length === 0 ? <p className="status-copy">No configured sources.</p> : sources.map(item => <div className="safe-row" key={item.id}><strong>{item.name}</strong><span>{item.source_type} · {item.enabled ? 'enabled' : 'disabled'}</span><span>{item.url_masked}</span><span>Secret reference: {item.has_secret_reference ? 'configured' : 'none'}</span><span>Schedule: {objectSummary(item.schedule_config)}</span></div>)}<button type="button" disabled title="Planned for T09-11F-3">Edit sources — planned F-3</button></section></div>
    <div className="search-grid"><section aria-label="Crawl tasks" className="search-pane"><h4>Crawl Tasks</h4>{tasks.length === 0 ? <p className="status-copy">No crawl tasks.</p> : tasks.map(item => <TaskRow item={item} key={item.id} />)}<button type="button" disabled title="Planned for T09-11F-3">Edit crawl tasks — planned F-3</button></section><section aria-label="Run-due dry-run" className="search-pane"><h4>Run-due Dry-run</h4><label>Dry-run sample limit<input aria-label="Dry-run sample limit" value="10" disabled /></label><p className="status-copy">The F-1 backend uses a fixed safe sample limit. This action never starts a crawl or changes task state.</p><button type="button" onClick={() => void runDryRun()} disabled={busy}>{busy ? 'Running...' : 'Run due dry-run'}</button>{dryRun && <div className="safe-row"><strong>Would run: {dryRun.would_run_count}</strong><span>External network disabled: {String(dryRun.external_network_disabled)}</span><span>State mutated: {String(dryRun.state_mutated)}</span>{dryRun.sample_tasks.map(item => <TaskRow item={item} key={item.id} />)}</div>}</section></div>
  </section>
}

export function EvidenceDetail({ item }: { item: SearchEvidence | null }) {
  return <section aria-label="Evidence detail" className="search-pane"><h4>Evidence Detail</h4>{item ? <div className="safe-row"><strong>{item.title}</strong><span>ID: {item.id}</span><span>{item.url_masked}</span><span>Source: {item.source_name}</span><span>Published: {displayDate(item.published_at)}</span><span>Fetched: {displayDate(item.fetched_at)}</span><span>{truncate(item.snippet)}</span><span>Content hash: {item.content_hash}</span><span>Credibility {item.credibility_score.toFixed(2)} · Freshness {item.freshness_score.toFixed(2)} · Relevance {item.relevance_score.toFixed(2)} · Quality {item.quality_score.toFixed(2)}</span><span>Safe metadata: unavailable in F-1</span></div> : <p className="status-copy">Select evidence to inspect its safe detail.</p>}</section>
}

function TaskRow({ item }: { item: SearchCrawlTask }) {
  return <div className="safe-row"><strong>{item.status} · {item.mode}</strong><span>Task: {item.id}</span><span>Source: {item.source_id ?? 'None'}</span><span>Scheduled: {displayDate(item.scheduled_at)}</span><span>Started: {displayDate(item.started_at)}</span><span>Finished: {displayDate(item.finished_at)}</span><span>Last error: {item.last_error ?? 'None'}</span><span>Result: {objectSummary(item.result_summary)}</span></div>
}