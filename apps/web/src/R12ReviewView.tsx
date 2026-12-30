import { useCallback, useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, type ApiClient, type R12ReviewEvent, type R12ReviewMode, type R12ReviewReviewer } from './api'
import { R12PreferenceConsole } from './R12PreferenceConsole'
import { currentReviewCandidates, reviewStatusLabel } from './r12ReviewUtils'
import './R12ReviewView.css'

type Props = { api: ApiClient; userId: string }
type ReviewDraft = {
  candidateId: string | null
  generation: number | null
  editedText: string
  freeText: string
  updatedAt: number
}

const REVIEW_DRAFT_TTL_MS = 24 * 60 * 60 * 1000

function currentTimeMs() {
  return Date.now()
}

function reviewDraftKey(userId: string, eventId: string) {
  return `inaba.r12.review.draft:${userId}:${eventId}`
}

function isReviewDraft(value: unknown): value is ReviewDraft {
  if (!value || typeof value !== 'object') return false
  const draft = value as Record<string, unknown>
  return (draft.candidateId === null || typeof draft.candidateId === 'string')
    && (draft.generation === null || typeof draft.generation === 'number')
    && typeof draft.editedText === 'string'
    && typeof draft.freeText === 'string'
    && typeof draft.updatedAt === 'number'
}

export function R12ReviewView({ api, userId }: Props) {
  const [events, setEvents] = useState<R12ReviewEvent[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [selected, setSelected] = useState<R12ReviewEvent | null>(null)
  const [modes, setModes] = useState<R12ReviewMode[]>([])
  const [reviewers, setReviewers] = useState<R12ReviewReviewer[]>([])
  const [statusFilter, setStatusFilter] = useState('')
  const [candidateOrder, setCandidateOrder] = useState<number | null>(null)
  const [editedText, setEditedText] = useState('')
  const [freeText, setFreeText] = useState('')
  const [scopeType, setScopeType] = useState<R12ReviewMode['scope_type']>('global')
  const [scopeId, setScopeId] = useState('')
  const [mode, setMode] = useState<R12ReviewMode['mode']>('off')
  const [passiveEnabled, setPassiveEnabled] = useState(true)
  const [proactiveEnabled, setProactiveEnabled] = useState(false)
  const [connectionIdentity, setConnectionIdentity] = useState('')
  const [proactiveTargetType, setProactiveTargetType] = useState<'private' | 'group'>('private')
  const [proactiveTargetId, setProactiveTargetId] = useState('')
  const [proactiveIntent, setProactiveIntent] = useState('')
  const [creatingProactive, setCreatingProactive] = useState(false)
  const [retryingOutboxId, setRetryingOutboxId] = useState('')
  const [reviewerId, setReviewerId] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const restoreDraft = useCallback((event: R12ReviewEvent) => {
    const key = reviewDraftKey(userId, event.id)
    if (event.status !== 'review_pending') {
      try {
        window.localStorage.removeItem(key)
      } catch (storageError) {
        setError(`无法清理审核草稿：${formatError(storageError)}`)
      }
      setCandidateOrder(null)
      setEditedText('')
      setFreeText('')
      return
    }
    try {
      const raw = window.localStorage.getItem(key)
      if (!raw) {
        setCandidateOrder(null)
        setEditedText('')
        setFreeText('')
        return
      }
      const value: unknown = JSON.parse(raw)
      if (!isReviewDraft(value)) {
        setError('本地审核草稿格式无效，请检查后重新选择候选。')
        return
      }
      if (Date.now() - value.updatedAt > REVIEW_DRAFT_TTL_MS) {
        window.localStorage.removeItem(key)
        setCandidateOrder(null)
        setEditedText('')
        setFreeText('')
        setNotice('超过 24 小时的审核草稿已过期。')
        return
      }
      const candidate = value.candidateId
        ? currentReviewCandidates(event).find(
          (item) => item.id === value.candidateId && item.generation === value.generation && item.is_valid,
        )
        : undefined
      setCandidateOrder(candidate?.display_order ?? null)
      setEditedText(candidate ? value.editedText : '')
      setFreeText(value.freeText)
      if (value.candidateId && !candidate) {
        setNotice('已恢复自由输入草稿；候选已更新，请重新选择候选后再编辑。')
      }
    } catch (storageError) {
      setError(`无法恢复审核草稿：${formatError(storageError)}`)
    }
  }, [userId])

  const clearDraft = (eventId: string) => {
    try {
      window.localStorage.removeItem(reviewDraftKey(userId, eventId))
      return true
    } catch (storageError) {
      setError(`无法清理审核草稿：${formatError(storageError)}`)
      return false
    }
  }

  const load = useCallback(async () => {
    try {
      const [nextEvents, nextModes, nextReviewers] = await Promise.all([
        api.listR12ReviewEvents(statusFilter),
        api.listR12ReviewModes(),
        api.listR12Reviewers(),
      ])
      setError('')
      setEvents(nextEvents)
      setModes(nextModes)
      setReviewers(nextReviewers)
      const nextId = selectedId && nextEvents.some((event) => event.id === selectedId)
        ? selectedId
        : nextEvents[0]?.id ?? ''
      setSelectedId(nextId)
      const nextSelected = nextId ? await api.getR12ReviewEvent(nextId) : null
      setSelected(nextSelected)
      if (nextSelected) restoreDraft(nextSelected)
    } catch (requestError) {
      setError(formatError(requestError))
    } finally {
      setLoading(false)
    }
  }, [api, restoreDraft, selectedId, statusFilter])

  useEffect(() => {
    void load()
  }, [load])

  const persistDraft = (
    event: R12ReviewEvent,
    order: number | null,
    nextEditedText: string,
    nextFreeText: string,
  ) => {
    if (event.status !== 'review_pending') return
    const candidates = currentReviewCandidates(event)
    const selectedCandidate = candidates.find((candidate) => candidate.display_order === order)
    const draft: ReviewDraft = {
      candidateId: selectedCandidate?.id ?? null,
      generation: candidates[0]?.generation ?? null,
      editedText: nextEditedText,
      freeText: nextFreeText,
      updatedAt: currentTimeMs(),
    }
    try {
      window.localStorage.setItem(reviewDraftKey(userId, event.id), JSON.stringify(draft))
    } catch (storageError) {
      setError(`无法保存审核草稿：${formatError(storageError)}`)
    }
  }

  const updateCandidate = (order: number, content: string) => {
    setCandidateOrder(order)
    setEditedText(content)
    if (selected) persistDraft(selected, order, content, freeText)
  }

  const updateEditedText = (value: string) => {
    setEditedText(value)
    if (selected) persistDraft(selected, candidateOrder, value, freeText)
  }

  const updateFreeText = (value: string) => {
    setFreeText(value)
    if (selected) persistDraft(selected, candidateOrder, editedText, value)
  }

  const candidates = useMemo(() => currentReviewCandidates(selected), [selected])
  const canDecide = selected?.status === 'review_pending'
  const isTrainingOnly = selected?.status === 'training_only'

  const selectEvent = async (eventId: string) => {
    setSelectedId(eventId)
    setCandidateOrder(null)
    setEditedText('')
    setFreeText('')
    if (!eventId) {
      setSelected(null)
      return
    }
    try {
      const event = await api.getR12ReviewEvent(eventId)
      setError('')
      setSelected(event)
      restoreDraft(event)
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const submitDecision = async (
    decisionKind: 'candidate' | 'edited' | 'free_text' | 'not_send' | 'training_only' | 'silence',
    send: boolean,
  ) => {
    if (!selected) return
    if (send && !window.confirm('这是最终人工确认。所选内容将加入发送 Outbox；队列回执不代表消息已送达。继续？')) {
      return
    }
    try {
      await api.decideR12ReviewEvent(selected.id, {
        decision_kind: decisionKind,
        candidate_order: decisionKind === 'candidate' || decisionKind === 'edited' ? candidateOrder ?? undefined : undefined,
        final_text: decisionKind === 'edited' ? editedText : decisionKind === 'free_text' ? freeText : undefined,
        send,
      })
      const draftCleared = clearDraft(selected.id)
      setCandidateOrder(null)
      setEditedText('')
      setFreeText('')
      setNotice(send ? '审核决定已保存至 Outbox；等待连接消费者回执。' : '审核决定与偏好反馈已保存，未发送。')
      setLoading(true)
      await load()
      if (!draftCleared) setError('审核决定已保存，但浏览器草稿未能清除。')
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const regenerate = async () => {
    if (!selected) return
    try {
      await api.regenerateR12ReviewCandidates(selected.id)
      const draftCleared = clearDraft(selected.id)
      setCandidateOrder(null)
      setEditedText('')
      setFreeText('')
      setNotice('已提交候选重新生成请求。')
      setLoading(true)
      await load()
      if (!draftCleared) setError('已重新生成候选，但浏览器草稿未能清除。')
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const retryOutbox = async () => {
    if (!selected?.outbox || selected.outbox.status !== 'failed') return
    setRetryingOutboxId(selected.outbox.id)
    try {
      await api.retryR12ReviewOutbox(selected.outbox.id)
      setNotice('已将明确失败的消息重新排入发送队列；结果仍以消费者回执为准。')
      setLoading(true)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    } finally {
      setRetryingOutboxId('')
    }
  }

  const saveMode = async (event: FormEvent) => {
    event.preventDefault()
    try {
      await api.setR12ReviewMode({
        scope_type: scopeType,
        scope_id: scopeType === 'global' ? null : scopeId.trim(),
        mode,
        passive_enabled: passiveEnabled,
        proactive_enabled: proactiveEnabled,
      })
      setNotice('审核范围配置已保存。')
      setLoading(true)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const saveReviewer = async (event: FormEvent) => {
    event.preventDefault()
    try {
      await api.setR12Reviewer({ connection_identity: connectionIdentity.trim(), qq_user_id: reviewerId.trim(), is_active: true })
      setReviewerId('')
      setNotice('QQ 审核者已授权。')
      setLoading(true)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const createProactiveReview = async (event: FormEvent) => {
    event.preventDefault()
    setCreatingProactive(true)
    try {
      await api.createR12ProactiveReview({
        connection_identity: connectionIdentity.trim(),
        target_type: proactiveTargetType,
        target_id: proactiveTargetId.trim(),
        idempotency_key: crypto.randomUUID(),
        intent: proactiveIntent.trim(),
      })
      setProactiveIntent('')
      setNotice('主动发言审核任务已创建；候选及发送状态请以任务记录为准。')
      setLoading(true)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    } finally {
      setCreatingProactive(false)
    }
  }

  const deactivateReviewer = async (reviewer: R12ReviewReviewer) => {
    try {
      await api.deactivateR12Reviewer(reviewer.connection_identity, reviewer.qq_user_id)
      setNotice('审核者权限已停用。')
      setLoading(true)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  return (
    <main className="r12-review-view">
      <header className="r12-review-header">
        <div>
          <p className="eyebrow">R12-A · 隔离审核工作流</p>
          <h1>四候选审核台</h1>
          <p>候选选择不会自动发送；最终确认只会写入 Outbox，实际投递由已配置的连接消费者执行。</p>
        </div>
        <button type="button" onClick={() => { setLoading(true); void load() }} disabled={loading}>刷新</button>
      </header>

      {error && <p className="r12-alert error-banner" role="alert">{error}</p>}
      {notice && <p className="r12-alert" role="status">{notice}</p>}

      <section className="r12-review-card" aria-labelledby="r12-mode-title">
        <h2 id="r12-mode-title">审核模式</h2>
        <form className="r12-mode-form" onSubmit={(event) => void saveMode(event)}>
          <label>范围
            <select value={scopeType} onChange={(event) => setScopeType(event.target.value as R12ReviewMode['scope_type'])}>
              <option value="global">全局</option>
              <option value="group">QQ群</option>
              <option value="private">私聊</option>
            </select>
          </label>
          {scopeType !== 'global' && <label>范围 ID
            <input value={scopeId} onChange={(event) => setScopeId(event.target.value)} required />
          </label>}
          <label>模式
            <select value={mode} onChange={(event) => setMode(event.target.value as R12ReviewMode['mode'])}>
              <option value="off">关闭</option>
              <option value="review">审核后发送</option>
              <option value="training_only">仅收集训练数据</option>
            </select>
          </label>
          <label className="r12-check"><input type="checkbox" checked={passiveEnabled} onChange={(event) => setPassiveEnabled(event.target.checked)} />被动回复</label>
          <label className="r12-check"><input type="checkbox" checked={proactiveEnabled} onChange={(event) => setProactiveEnabled(event.target.checked)} />主动发言审核</label>
          <button type="submit">保存范围</button>
        </form>
        <ul className="r12-mode-list">
          {modes.map((item) => (
            <li key={`${item.scope_type}:${item.scope_id ?? 'global'}`}>
              <strong>{item.scope_type === 'global' ? '全局' : `${item.scope_type}:${item.scope_id}`}</strong>
              <span>{item.mode} · 被动 {item.passive_enabled ? '开' : '关'} · 主动 {item.proactive_enabled ? '开' : '关'}</span>
            </li>
          ))}
          {modes.length === 0 && <li>未设置审核范围，默认关闭。</li>}
        </ul>
      </section>

      <section className="r12-review-card" aria-labelledby="r12-reviewers-title">
        <h2 id="r12-reviewers-title">QQ 审核者</h2>
        <form className="r12-reviewer-form" onSubmit={(event) => void saveReviewer(event)}>
          <label>稳定连接身份<input value={connectionIdentity} onChange={(event) => setConnectionIdentity(event.target.value)} required /></label>
          <label>审核者 QQ ID<input value={reviewerId} onChange={(event) => setReviewerId(event.target.value)} required /></label>
          <button type="submit">授权审核者</button>
        </form>
        <ul className="r12-mode-list">
          {reviewers.map((reviewer) => (
            <li key={`${reviewer.connection_identity}:${reviewer.qq_user_id}`}>
              <strong>{reviewer.qq_user_id}</strong>
              <span>{reviewer.connection_identity} · {reviewer.is_active ? '已授权' : '已停用'}</span>
              {reviewer.is_active && <button type="button" className="secondary-button" onClick={() => void deactivateReviewer(reviewer)}>停用</button>}
            </li>
          ))}
          {reviewers.length === 0 && <li>没有已授权的 QQ 审核者。</li>}
        </ul>
      </section>

      <section className="r12-review-card" aria-labelledby="r12-proactive-title">
        <h2 id="r12-proactive-title">创建主动发言审核</h2>
        <form className="r12-proactive-form" onSubmit={(event) => void createProactiveReview(event)}>
          <label>稳定连接身份<input value={connectionIdentity} onChange={(event) => setConnectionIdentity(event.target.value)} required /></label>
          <label>目标类型
            <select value={proactiveTargetType} onChange={(event) => setProactiveTargetType(event.target.value as 'private' | 'group')}>
              <option value="private">私聊</option>
              <option value="group">QQ群</option>
            </select>
          </label>
          <label>目标 ID<input value={proactiveTargetId} onChange={(event) => setProactiveTargetId(event.target.value)} required /></label>
          <label className="r12-proactive-intent">发言意图<textarea value={proactiveIntent} onChange={(event) => setProactiveIntent(event.target.value)} required rows={3} /></label>
          <button type="submit" disabled={creatingProactive}>{creatingProactive ? '创建中…' : '创建审核任务'}</button>
        </form>
        <p className="r12-meta">此操作只创建审核任务，不会直接发送消息；候选和草稿会保留，草稿 24 小时后过期。</p>
      </section>

      <section className="r12-review-workspace" aria-label="审核任务与候选">
        <aside className="r12-review-card r12-queue">
          <div className="r12-section-heading">
            <h2>审核任务</h2>
            <select aria-label="任务状态筛选" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
              <option value="">全部状态</option>
              <option value="review_pending">待审核</option>
              <option value="training_only">仅训练数据</option>
              <option value="generation_failed">生成失败</option>
              <option value="decided">已决定</option>
              <option value="expired">已过期</option>
            </select>
          </div>
          {loading && <p role="status">正在加载任务…</p>}
          <ul className="r12-task-list">
            {events.map((event) => (
              <li key={event.id}>
                <button
                  type="button"
                  className={event.id === selectedId ? 'r12-task active' : 'r12-task'}
                  onClick={() => void selectEvent(event.id)}
                >
                  <span className="r12-task-top"><strong>{reviewStatusLabel(event.status)}</strong><time>{new Date(event.created_at).toLocaleString()}</time></span>
                  <span>{event.message_type} · {event.target_id}</span>
                  <span className="r12-task-input">{event.input_text || event.proactive_intent}</span>
                </button>
              </li>
            ))}
            {!loading && events.length === 0 && <li className="r12-empty">没有符合条件的审核任务。</li>}
          </ul>
        </aside>

        <article className="r12-review-card r12-detail">
          {!selected ? <p>选择任务查看冻结上下文和候选。</p> : (
            <>
              <div className="r12-section-heading">
                <div>
                  <p className="eyebrow">{selected.is_proactive ? '主动发言意图' : '被动消息审核'}</p>
                  <h2>{reviewStatusLabel(selected.status)}</h2>
                </div>
                <button type="button" className="secondary-button" onClick={() => void regenerate()} disabled={selected.status === 'decided' || selected.status === 'expired' || selected.status === 'generating'}>
                  重新生成候选
                </button>
              </div>
              <p className="r12-original-text"><strong>输入：</strong>{selected.input_text}</p>
              <p className="r12-meta">Persona {selected.persona_id ?? '未绑定'} / {selected.persona_version ?? '未知'} · 模型 {selected.model_version ?? '待生成'}</p>
              <p className="r12-meta">候选选择与最终确认是两个独立操作；编辑稿会按当前管理员保存在此浏览器，并在决定后清除。</p>
              <fieldset className="r12-candidates" disabled={!canDecide && !isTrainingOnly}>
                <legend>四个不同候选（选择后可修改）</legend>
                {candidates.map((candidate) => (
                  <label className="r12-candidate" key={candidate.id}>
                    <input
                      type="radio"
                      name="r12-candidate"
                      checked={candidateOrder === candidate.display_order}
                      disabled={!candidate.is_valid}
                      onChange={() => updateCandidate(candidate.display_order, candidate.content)}
                    />
                    <span>
                      <strong>候选 {candidate.display_order}</strong>
                      <small>
                        原始顺序 {candidate.source_order} · 第 {candidate.generation} 轮 · {candidate.model_version ?? '模型未知'}
                        {' · 分数 '}{candidate.preference_score?.toFixed(2) ?? '—'}
                        {candidate.ranker_version ? ` · ${candidate.ranker_version}` : ''}
                      </small>
                      {candidate.ranking_reasons?.length ? (
                        <small>排序依据：{candidate.ranking_reasons.map(rankingReasonLabel).join('、')}</small>
                      ) : null}
                      {candidate.is_valid ? candidate.content : `无效候选：${candidate.invalid_reason}`}
                    </span>
                  </label>
                ))}
                {candidates.length === 0 && <p className="r12-empty">尚无有效候选。检查生成配置或重新生成。</p>}
              </fieldset>
              <label className="r12-field">基于所选候选编辑
                <textarea value={editedText} onChange={(event) => updateEditedText(event.target.value)} disabled={!canDecide || candidateOrder === null} rows={3} maxLength={8000} />
              </label>
              <label className="r12-field">自由输入最终回复
                <textarea value={freeText} onChange={(event) => updateFreeText(event.target.value)} disabled={!canDecide} rows={3} maxLength={8000} />
              </label>
              <div className="r12-decision-actions">
                <button type="button" onClick={() => void submitDecision('candidate', true)} disabled={!canDecide || candidateOrder === null}>最终确认并加入发送队列</button>
                <button type="button" className="secondary-button" onClick={() => void submitDecision('edited', true)} disabled={!canDecide || candidateOrder === null || !editedText.trim()}>最终确认编辑稿</button>
                <button type="button" className="secondary-button" onClick={() => void submitDecision('free_text', true)} disabled={!canDecide || !freeText.trim()}>最终确认自由输入</button>
                <button type="button" className="secondary-button" onClick={() => void submitDecision('training_only', false)} disabled={!canDecide && !isTrainingOnly}>仅保存训练数据</button>
                {selected.is_proactive
                  ? <button type="button" className="danger-button" onClick={() => void submitDecision('silence', false)} disabled={!canDecide}>保持沉默</button>
                  : <button type="button" className="danger-button" onClick={() => void submitDecision('not_send', false)} disabled={!canDecide}>不发送</button>}
              </div>
              <details className="r12-context">
                <summary>查看冻结上下文</summary>
                <pre>{JSON.stringify(selected.context_snapshot, null, 2)}</pre>
              </details>
              {selected.decision && <p className="r12-meta">最终决定：{selected.decision.decision_kind} · {selected.decision.send_requested ? '已请求发送' : '未发送'}</p>}
              {selected.outbox && (
                <div className="r12-outbox-status">
                  <p>Outbox：{selected.outbox.status} · 尝试 {selected.outbox.attempt_count}{selected.outbox.error_code ? ` (${selected.outbox.error_code})` : ''}</p>
                  {selected.outbox.external_message_id && <p>外部消息 ID：{selected.outbox.external_message_id}</p>}
                  {selected.outbox.status === 'failed' && (
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={retryingOutboxId === selected.outbox.id}
                      onClick={() => void retryOutbox()}
                    >
                      {retryingOutboxId === selected.outbox.id ? '重新排队中…' : '重试明确失败的消息'}
                    </button>
                  )}
                  {selected.outbox.status === 'unknown' && <p>结果不确定；为避免重复发送，不能自动重试。</p>}
                </div>
              )}
            </>
          )}
        </article>
      </section>
      <R12PreferenceConsole api={api} />
    </main>
  )
}

function formatError(error: unknown) {
  if (error instanceof ApiError) return error.message
  return error instanceof Error ? error.message : '请求失败'
}

function rankingReasonLabel(reason: string) {
  return ({
    preference_concise: '偏好简洁',
    preference_detailed: '偏好详细',
    preference_natural_lively: '自然活泼',
    avoids_customer_service_ending: '避免客服式结尾',
    preferred_closing: '符合结尾偏好',
    topic_fact_careful: '话题事实审慎',
    ranking_disabled: '排序策略关闭',
  } as Record<string, string>)[reason] ?? reason
}
