import { useEffect, useEffectEvent, useState } from 'react'
import type {
  ApiClient, QQEventTrace, QQGroupPolicy, QQGroupPolicyWrite, QQReplyMode, QQRuntimePolicy, QQTransportStatus,
} from './api'

const REPLY_MODES: Record<QQReplyMode, string> = {
  off: '不回复', mention: '仅 @ / 引用机器人', mention_or_keyword: '@ / 引用 / 称呼昵称', all: '全部消息（需谨慎）',
}

const SINK_LABELS: Record<QQTransportStatus['outbound_sink'], string> = {
  disabled: '外发已关闭', contract_capture: '合成契约捕获（不连接真实 QQ）', onebot_unverified: 'OneBot 端点未验证', unreachable: '外发端点不可达',
}

const NAPCAT_LABELS: Record<QQTransportStatus['napcat_state'], string> = {
  not_deployed: 'NapCat 未部署', broker_unhealthy: 'NapCat 代理异常', broker_healthy: 'NapCat 代理正常',
}

const DECISIONS = ['', 'replied', 'ignored', 'batched', 'failed', 'rate_limited', 'stopped', 'recalled', 'review'] as const

function splitList(value: string): string[] {
  return value.split(/[\s,，]+/).map(item => item.trim()).filter(Boolean)
}

function toDraft(group: QQGroupPolicy): QQGroupPolicyWrite & { keywordsText: string; allowText: string; blockText: string } {
  return {
    enabled: group.enabled,
    reply_mode: group.reply_mode,
    nickname_keywords: group.nickname_keywords,
    cooldown_seconds: group.cooldown_seconds,
    per_minute_limit: group.per_minute_limit,
    user_allowlist: [],
    user_blocklist: [],
    admin_bypass_cooldown: group.admin_bypass_cooldown,
    keywordsText: group.nickname_keywords.join('，'),
    allowText: '',
    blockText: '',
  }
}

export function QQOperationsPanel({ api, policy, onPolicy }: { api: ApiClient; policy: QQRuntimePolicy | null; onPolicy: (next: QQRuntimePolicy) => void }) {
  const [transport, setTransport] = useState<QQTransportStatus | null>(null)
  const [groups, setGroups] = useState<QQGroupPolicy[]>([])
  const [selected, setSelected] = useState('')
  const [draft, setDraft] = useState<ReturnType<typeof toDraft> | null>(null)
  const [traces, setTraces] = useState<QQEventTrace[]>([])
  const [decision, setDecision] = useState('')
  const [batchDraft, setBatchDraft] = useState<{ window: number; wait: number; items: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const batch = batchDraft ?? (policy ? { window: policy.batch_window_ms, wait: policy.batch_max_wait_ms, items: policy.batch_max_items } : { window: 0, wait: 0, items: 0 })
  const setBatch = setBatchDraft

  async function refresh(filter = decision) {
    const [nextTransport, nextGroups, nextTraces] = await Promise.all([
      api.getQQTransportStatus(), api.listQQGroupPolicies(), api.listQQEventTraces(50, filter || undefined),
    ])
    setTransport(nextTransport)
    setGroups(nextGroups)
    setTraces(nextTraces)
  }
  const refreshOnFilter = useEffectEvent((filter: string) => {
    void refresh(filter).catch(() => setError('QQ 运行状态加载失败。'))
  })

  useEffect(() => {
    refreshOnFilter(decision)
  }, [decision])

  const choose = (groupId: string) => {
    setSelected(groupId)
    const group = groups.find(item => item.group_id === groupId)
    setDraft(group ? toDraft(group) : null)
  }

  const saveGroup = async () => {
    if (!selected || !draft) return
    setBusy(true); setError(''); setMessage('')
    try {
      const { keywordsText, allowText, blockText, ...rest } = draft
      const saved = await api.putQQGroupPolicy(selected, {
        ...rest,
        nickname_keywords: splitList(keywordsText),
        user_allowlist: splitList(allowText),
        user_blocklist: splitList(blockText),
        confirm_phrase: 'UPDATE QQ SAFETY POLICY',
        request_id: `qq-group-${Date.now()}`,
      })
      setGroups(groups.map(item => item.group_id === saved.group_id ? saved : item))
      setDraft(toDraft(saved))
      setMessage('群策略已保存并写入审计。')
    } catch (exc) {
      setError(`群策略保存失败：${exc instanceof Error ? exc.message : '未知错误'}`)
    } finally { setBusy(false) }
  }

  const saveBatch = async () => {
    setBusy(true); setError(''); setMessage('')
    try {
      onPolicy(await api.updateQQRuntimePolicy({
        batch_window_ms: batch.window, batch_max_wait_ms: batch.wait, batch_max_items: batch.items,
        confirm_phrase: 'UPDATE QQ SAFETY POLICY', request_id: `qq-batch-${Date.now()}`,
      }))
      setBatchDraft(null)
      setMessage('消息合并参数已保存。')
    } catch (exc) {
      setError(`消息合并参数保存失败：${exc instanceof Error ? exc.message : '未知错误'}`)
    } finally { setBusy(false) }
  }

  const recover = async () => {
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await api.recoverQQBuffered()
      setMessage(`已恢复 ${result.recovered_batches} 批 / ${result.recovered_messages} 条，丢弃 ${result.discarded_messages} 条已处理消息。`)
      await refresh()
    } catch {
      setError('缓冲消息恢复失败。')
    } finally { setBusy(false) }
  }

  return <section className="qq-safety-controls" aria-label="QQ 运行与群策略">
    <h3>QQ 通道运行状态</h3>
    {error && <p role="alert" className="error-banner">{error}</p>}
    {message && <p role="status" className="debug-status">{message}</p>}
    {transport ? <dl className="qq-login-status" aria-label="QQ 通道状态">
      <dt>入站</dt><dd>{transport.inbound_enabled ? '已启用' : '已关闭'}</dd>
      <dt>外发目标</dt><dd>{SINK_LABELS[transport.outbound_sink]}</dd>
      <dt>真实 QQ 登录</dt><dd>否</dd>
      <dt>NapCat</dt><dd>{NAPCAT_LABELS[transport.napcat_state]}</dd>
      <dt>推理</dt><dd>{transport.inference_enabled ? '允许' : '已阻止'}{transport.emergency_stop ? '（紧急停止中）' : ''}</dd>
      <dt>缓冲消息</dt><dd>{transport.buffered_messages}（可恢复 {transport.recoverable_messages}）</dd>
    </dl> : <p>通道状态加载中。</p>}
    <button type="button" disabled={busy} onClick={() => void refresh().catch(() => setError('QQ 运行状态刷新失败。'))}>刷新状态</button>
    <button type="button" disabled={busy || !transport?.recoverable_messages} onClick={() => void recover()}>恢复滞留缓冲消息</button>

    <h3>连续消息合并</h3>
    {policy ? <div className="qq-login-actions">
      <label>合并窗口（毫秒）<input aria-label="合并窗口毫秒" type="number" min={0} max={3000} value={batch.window} disabled={busy} onChange={event => setBatch({ ...batch, window: Number(event.target.value) })} /></label>
      <label>最长等待（毫秒）<input aria-label="最长等待毫秒" type="number" min={1000} max={10000} value={batch.wait} disabled={busy} onChange={event => setBatch({ ...batch, wait: Number(event.target.value) })} /></label>
      <label>单批最多条数<input aria-label="单批最多条数" type="number" min={2} max={10} value={batch.items} disabled={busy} onChange={event => setBatch({ ...batch, items: Number(event.target.value) })} /></label>
      <button type="button" disabled={busy} onClick={() => void saveBatch()}>保存合并参数</button>
    </div> : <p>策略加载中。</p>}

    <h3>群聊回复规则</h3>
    <p>仅可配置部署级白名单内的群。保存会整体替换该群的用户白/黑名单。</p>
    <label>选择群
      <select aria-label="选择群" value={selected} onChange={event => choose(event.target.value)} disabled={busy}>
        <option value="">请选择</option>
        {groups.map(group => <option key={group.group_id} value={group.group_id}>{group.group_id_masked}{group.configured ? '' : '（默认）'}</option>)}
      </select>
    </label>
    {draft && <div className="qq-login-actions" aria-label="群策略编辑">
      <label><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} />启用该群</label>
      <label>回复模式
        <select aria-label="回复模式" value={draft.reply_mode} disabled={busy} onChange={event => setDraft({ ...draft, reply_mode: event.target.value as QQReplyMode })}>
          {Object.entries(REPLY_MODES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <label>昵称关键词<input aria-label="昵称关键词" value={draft.keywordsText} disabled={busy} onChange={event => setDraft({ ...draft, keywordsText: event.target.value })} /></label>
      <label>冷却秒数<input aria-label="冷却秒数" type="number" min={0} max={3600} value={draft.cooldown_seconds} disabled={busy} onChange={event => setDraft({ ...draft, cooldown_seconds: Number(event.target.value) })} /></label>
      <label>每分钟上限<input aria-label="群每分钟上限" type="number" min={1} max={100} value={draft.per_minute_limit} disabled={busy} onChange={event => setDraft({ ...draft, per_minute_limit: Number(event.target.value) })} /></label>
      <label><input type="checkbox" checked={draft.admin_bypass_cooldown} disabled={busy} onChange={event => setDraft({ ...draft, admin_bypass_cooldown: event.target.checked })} />群管理员可跳过冷却</label>
      <label>用户白名单（QQ 号，逗号分隔）<input aria-label="用户白名单" value={draft.allowText} disabled={busy} onChange={event => setDraft({ ...draft, allowText: event.target.value })} /></label>
      <label>用户黑名单（QQ 号，逗号分隔）<input aria-label="用户黑名单" value={draft.blockText} disabled={busy} onChange={event => setDraft({ ...draft, blockText: event.target.value })} /></label>
      <p className="status-copy">当前白名单：{groups.find(item => item.group_id === selected)?.user_allowlist_masked.join('，') || '无'} · 黑名单：{groups.find(item => item.group_id === selected)?.user_blocklist_masked.join('，') || '无'}</p>
      <button type="button" disabled={busy} onClick={() => void saveGroup()}>保存群策略</button>
    </div>}

    <h3>消息处理轨迹（脱敏）</h3>
    <label>筛选
      <select aria-label="轨迹筛选" value={decision} onChange={event => setDecision(event.target.value)}>
        {DECISIONS.map(value => <option key={value} value={value}>{value || '全部'}</option>)}
      </select>
    </label>
    <ol className="qq-trace-list" aria-label="QQ 消息轨迹">
      {traces.map(trace => <li key={trace.trace_id}>{new Date(trace.created_at).toLocaleTimeString()} · {trace.message_type ?? trace.notice_type ?? trace.post_type} · {trace.group_id_masked ?? '私聊'} · {trace.user_id_masked ?? ''} · <strong>{trace.decision}</strong> · {trace.reason}{trace.content_preview ? ` · ${trace.content_preview}` : ''}</li>)}
    </ol>
    {traces.length === 0 && <p>暂无轨迹。</p>}
  </section>
}
