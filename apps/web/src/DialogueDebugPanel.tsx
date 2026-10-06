import { useEffect, useState } from 'react'
import type { ApiClient, CharacterCard, DebugSendResult, DebugSession, DebugSessionDetail } from './api'

const CLEAR_CONFIRMATION = 'CLEAR_DEBUG_SESSION'
const SAFE_CONTEXT_KEYS = new Set(['persona_version', 'recent_message_count', 'memory_count', 'knowledge_chunk_count', 'behavior_example_count', 'runtime_mode'])

function safeError(error: unknown): string {
  return error instanceof Error && 'status' in error ? 'Debug request was rejected. Check the selected session and permitted override.' : 'Debug request could not be completed.'
}

function shortId(value: string | null): string { return value ? `${value.slice(0, 8)}...` : 'None' }

export function safeContextEntries(value: Record<string, unknown> | undefined): [string, string][] {
  return Object.entries(value ?? {}).filter(([key]) => SAFE_CONTEXT_KEYS.has(key)).map(([key, item]) => [key, String(item)])
}

export function DialogueDebugPanel({ api }: { api: ApiClient }) {
  const [sessions, setSessions] = useState<DebugSession[]>([])
  const [cards, setCards] = useState<CharacterCard[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [detail, setDetail] = useState<DebugSessionDetail | null>(null)
  const [scope, setScope] = useState('dialogue-debug')
  const [createCardId, setCreateCardId] = useState('')
  const [cardId, setCardId] = useState('')
  const [clearPhrase, setClearPhrase] = useState('')
  const [draft, setDraft] = useState('')
  const [providerOverride, setProviderOverride] = useState('')
  const [modelOverride, setModelOverride] = useState('')
  const [includeContext, setIncludeContext] = useState(true)
  const [includeRawDebug, setIncludeRawDebug] = useState(false)
  const [result, setResult] = useState<DebugSendResult | null>(null)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = async (chooseId = selectedId) => {
    const [nextSessions, nextCards] = await Promise.all([api.listDebugSessions(), api.listCards()])
    setSessions(nextSessions)
    setCards(nextCards)
    if (chooseId) {
      const nextDetail = await api.getDebugSession(chooseId)
      setDetail(nextDetail)
      setCardId(nextDetail.card_id ?? '')
    }
  }

  useEffect(() => { void load().catch(() => setError('Dialogue Debug data could not be loaded.')) }, [api])

  const selectSession = async (debugId: string) => {
    setError(''); setStatus(''); setResult(null); setSelectedId(debugId)
    try {
      const nextDetail = await api.getDebugSession(debugId)
      setDetail(nextDetail); setCardId(nextDetail.card_id ?? '')
    } catch (requestError) { setError(safeError(requestError)) }
  }

  const createSession = async () => {
    setBusy(true); setError(''); setStatus('')
    try {
      const created = await api.createDebugSession({ scope: scope.trim() || 'dialogue-debug', card_id: createCardId || null })
      setSelectedId(created.id); setCardId(created.card_id ?? ''); setStatus('Debug session created.')
      await load(created.id)
    } catch (requestError) { setError(safeError(requestError)) } finally { setBusy(false) }
  }

  const switchCard = async () => {
    if (!selectedId) return
    setBusy(true); setError(''); setStatus('')
    try {
      await api.switchDebugSessionCard(selectedId, { card_id: cardId || null })
      setStatus('Selected debug session card updated.'); await load(selectedId)
    } catch (requestError) { setError(safeError(requestError)) } finally { setBusy(false) }
  }

  const clearSession = async () => {
    if (!selectedId || clearPhrase !== CLEAR_CONFIRMATION) return
    setBusy(true); setError(''); setStatus('')
    try {
      await api.clearDebugSession(selectedId, { confirm: CLEAR_CONFIRMATION })
      setClearPhrase(''); setResult(null); setStatus('Debug session history cleared.'); await load(selectedId)
    } catch (requestError) { setError(safeError(requestError)) } finally { setBusy(false) }
  }

  const send = async () => {
    const content = draft.trim()
    if (!selectedId || !content) return
    setBusy(true); setError(''); setStatus('')
    try {
      const nextResult = await api.sendDebugMessage(selectedId, { content, provider_override: providerOverride.trim() || undefined, model_override: modelOverride.trim() || undefined, raw_debug: includeRawDebug })
      setResult(nextResult); setDraft(''); setStatus('Debug message sent.'); await load(selectedId)
    } catch (requestError) { setError(safeError(requestError)) } finally { setBusy(false) }
  }

  return <section className="dialogue-debug-panel" aria-label="Dialogue Debug">
    <div><p className="eyebrow">Admin only · Redacted</p><h3>Dialogue Debug</h3><p>Session-scoped ChatService diagnostics. Raw prompts, memory, knowledge, credentials, and request headers are never displayed.</p></div>
    {error && <p role="alert" className="error-banner">{error}</p>}
    {status && <p role="status" className="debug-status">{status}</p>}
    <div className="debug-grid">
      <section aria-label="Debug session list" className="debug-pane"><div className="debug-section-heading"><h4>Debug Sessions</h4><button type="button" onClick={() => void load()} disabled={busy}>Refresh</button></div>
        <label>Scope<input aria-label="Debug session scope" value={scope} onChange={event => setScope(event.target.value)} maxLength={128} /></label>
        <label>Create with card<select aria-label="Create debug session card" value={createCardId} onChange={event => setCreateCardId(event.target.value)}><option value="">No card</option>{cards.map(card => <option key={card.card_id} value={card.card_id}>{card.name} ({card.card_id})</option>)}</select></label>
        <button type="button" onClick={() => void createSession()} disabled={busy}>Create debug session</button>
        <div className="debug-session-list">{sessions.length === 0 ? <p className="status-copy">No debug sessions yet.</p> : sessions.map(session => <button type="button" key={session.id} className={`debug-session-row ${session.id === selectedId ? 'active' : ''}`} onClick={() => void selectSession(session.id)}><strong>{session.scope}</strong><span>card: {session.card_id ?? 'None'}</span><span>session: {shortId(session.session_id)}</span><time>{new Date(session.updated_at).toLocaleString()}</time></button>)}</div>
      </section>
      <section aria-label="Debug session detail" className="debug-pane"><h4>Session Detail</h4>{detail ? <>
        <dl className="debug-details"><dt>Session ID</dt><dd>{detail.session_id}</dd><dt>Scope</dt><dd>{detail.scope}</dd><dt>Card</dt><dd>{detail.card_id ?? 'None'}</dd><dt>Message count</dt><dd>{detail.message_count}</dd></dl>
        <label>Switch card<select aria-label="Switch debug session card" value={cardId} onChange={event => setCardId(event.target.value)}><option value="">No card</option>{cards.map(card => <option key={card.card_id} value={card.card_id}>{card.name} ({card.card_id})</option>)}</select></label><button type="button" onClick={() => void switchCard()} disabled={busy}>Switch card</button>
        <h5>Message History</h5><div className="debug-history">{detail.message_summary.length === 0 ? <p className="status-copy">No messages in this debug session.</p> : detail.message_summary.map((message, index) => <div className="debug-history-row" key={`${message.content_hash}-${index}`}><strong>{message.role}</strong><span>length: {message.content_length}</span><span>hash: {message.content_hash}</span></div>)}</div>
        <h5>Clear Session</h5><label>Clear confirmation<input aria-label="Debug clear confirmation" value={clearPhrase} onChange={event => setClearPhrase(event.target.value)} placeholder={CLEAR_CONFIRMATION} /></label><button type="button" onClick={() => void clearSession()} disabled={busy || clearPhrase !== CLEAR_CONFIRMATION}>Clear debug session</button>
        <h5>Audit</h5><div className="debug-history">{detail.audits.map((audit, index) => <div className="debug-history-row" key={`${audit.action}-${audit.created_at}-${index}`}><strong>{audit.action} · {audit.result}</strong><span>{new Date(audit.created_at).toLocaleString()}</span></div>)}</div>
      </> : <p className="status-copy">Select a debug session to inspect its safe summary.</p>}</section>
    </div>
    <section aria-label="Debug composer" className="debug-composer"><h4>Composer</h4><textarea aria-label="Debug message" value={draft} onChange={event => setDraft(event.target.value)} maxLength={8000} placeholder="Send a scoped debug message" disabled={busy || !selectedId} /><div className="debug-override-grid"><label>Provider override<input aria-label="Provider override" value={providerOverride} onChange={event => setProviderOverride(event.target.value)} placeholder="external-openai" disabled={busy || !selectedId} /></label><label>Model override<input aria-label="Model override" value={modelOverride} onChange={event => setModelOverride(event.target.value)} placeholder="one-send model" disabled={busy || !selectedId} /></label></div><label className="debug-checkbox"><input aria-label="Include context summary" type="checkbox" checked={includeContext} onChange={event => setIncludeContext(event.target.checked)} />Include context summary</label><label className="debug-checkbox"><input aria-label="Include raw debug summary" type="checkbox" checked={includeRawDebug} onChange={event => setIncludeRawDebug(event.target.checked)} />Include raw debug summary</label><button type="button" onClick={() => void send()} disabled={busy || !selectedId || !draft.trim()}>{busy ? 'Sending...' : 'Send debug message'}</button></section>
    {result && <DebugResult result={result} includeContext={includeContext} />}
  </section>
}

export function DebugResult({ result, includeContext }: { result: DebugSendResult; includeContext: boolean }) {
  const context = result.debug_payload?.context
  const modelMessages = result.debug_payload?.model_messages
  return <section className="debug-result" aria-live="polite"><h4>Debug Result</h4><strong>{result.assistant_message}</strong><dl className="debug-details"><dt>Trace ID</dt><dd>{result.trace_id}</dd><dt>Final provider</dt><dd>{result.provider}</dd><dt>Final model</dt><dd>{result.model_id ?? 'unavailable'}</dd><dt>Runtime</dt><dd>{result.runtime_mode}</dd><dt>Override source</dt><dd>{result.model_id ? 'send_override or runtime default' : 'unavailable'}</dd></dl><h5>Timing</h5><dl className="debug-details">{Object.entries(result.timing).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? 'unavailable'}</dd></div>)}</dl>{includeContext && <section aria-label="Context summary"><h5>Context Summary</h5>{context ? <dl className="debug-details">{safeContextEntries(context).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl> : <p className="status-copy">Context summary unavailable unless raw debug summary is requested.</p>}</section>}<details aria-label="Raw Debug Summary"><summary>Raw Debug Summary</summary>{result.debug_payload_available && modelMessages ? <div><p>Redacted debug summary only.</p><dl className="debug-details"><dt>Message count</dt><dd>{modelMessages.message_count ?? 'unavailable'}</dd><dt>Roles</dt><dd>{modelMessages.roles?.join(', ') || 'unavailable'}</dd><dt>Content lengths</dt><dd>{modelMessages.content_lengths?.join(', ') || 'unavailable'}</dd><dt>Content hashes</dt><dd>{modelMessages.content_hashes?.join(', ') || 'unavailable'}</dd></dl></div> : <p className="status-copy">Raw debug summary was not requested or is unavailable.</p>}</details></section>
}