import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type {
  ApiClient, CharacterCard, QQBindingChallengeStatus, QQChannelEvent, QQLoginAction,
  QQLoginStatus, QQRuntimePolicy, QQSimulation,
} from './api'
import { QQOperationsPanel } from './QQOperationsPanel'

const CONFIRMATIONS: Record<QQLoginAction, string> = {
  start: 'START QQ LOGIN RUNTIME',
  stop: 'STOP QQ LOGIN RUNTIME',
  prepare: 'PREPARE QQ LOGIN',
  cancel: 'CANCEL QQ LOGIN',
  test_send: 'SEND QQ CANARY TEST',
}

const STATUS_LABELS: Record<string, string> = {
  authenticated: '已登录', disabled: '已禁用', failed: '失败', healthy: '正常', idle: '空闲', loading: '加载中', login_pending: '等待扫码', not_configured: '未配置', pending: '等待扫码', ready: '就绪', stopped: '已停止', unavailable: '不可用', unknown: '未知',
}

function statusLabel(value: string | undefined): string {
  return STATUS_LABELS[value ?? 'loading'] ?? value ?? STATUS_LABELS.loading
}

export function QQLoginPanel({ api }: { api: ApiClient }) {
  const [status, setStatus] = useState<QQLoginStatus | null>(null)
  const [cards, setCards] = useState<CharacterCard[]>([])
  const [qqCardId, setQqCardId] = useState('')
  const [authorized, setAuthorized] = useState(false)
  const [qrUrl, setQrUrl] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [policy, setPolicy] = useState<QQRuntimePolicy | null>(null)
  const [events, setEvents] = useState<QQChannelEvent[]>([])
  const [binding, setBinding] = useState<{ is_bound: boolean; qq_subject_masked: string | null; bound_at: string | null } | null>(null)
  const [challengeId, setChallengeId] = useState('')
  const [challengeCode, setChallengeCode] = useState('')
  const [challengeState, setChallengeState] = useState<QQBindingChallengeStatus | null>(null)
  const [simulation, setSimulation] = useState<QQSimulation | null>(null)
  const [policyBusy, setPolicyBusy] = useState(false)
  const qrUrlRef = useRef<string | null>(null)

  const clearQr = () => {
    if (qrUrlRef.current) URL.revokeObjectURL(qrUrlRef.current)
    qrUrlRef.current = null
    setQrUrl(null)
  }
  const loadStatus = useEffectEvent(async () => {
    const nextStatus = await api.getQQLoginStatus()
    setStatus(nextStatus)
    if (nextStatus.qr_available) await loadQr()
    else clearQr()
  })
  const reportLoadError = useEffectEvent(() => setError('QQ 登录状态加载失败。'))
  async function loadQr() {
    const blob = await api.getQQLoginQr()
    clearQr()
    const nextUrl = URL.createObjectURL(blob)
    qrUrlRef.current = nextUrl
    setQrUrl(nextUrl)
  }
  const loadInitialData = useEffectEvent(() => {
    void loadStatus().catch(reportLoadError)
    void Promise.all([api.listCards(), api.listCardBindings()]).then(([nextCards, bindings]) => {
      setCards(nextCards.filter(card => card.status !== 'archived'))
      setQqCardId(bindings.find(binding => binding.scope === 'qq-default')?.card_id ?? '')
    }).catch(() => setError('QQ 角色卡配置加载失败。'))
    void Promise.all([api.getQQRuntimePolicy(), api.listQQChannelEvents(), api.getQQBinding()])
      .then(([nextPolicy, nextEvents, nextBinding]) => {
        setPolicy(nextPolicy)
        setEvents(nextEvents)
        setBinding(nextBinding)
      })
      .catch(() => setError('QQ 安全策略或消息状态加载失败。'))
  })

  useEffect(() => {
    loadInitialData()
    return () => {
      if (qrUrlRef.current) URL.revokeObjectURL(qrUrlRef.current)
      qrUrlRef.current = null
    }
  }, [])

  useEffect(() => {
    if (!challengeId || challengeState?.state === 'completed' || challengeState?.state === 'expired') return
    const interval = window.setInterval(() => {
      void api.getQQBindingChallenge(challengeId).then(setChallengeState).catch(() => setError('QQ 绑定状态刷新失败。'))
    }, 2000)
    return () => window.clearInterval(interval)
  }, [api, challengeId, challengeState?.state])

  useEffect(() => {
    if (status?.login_state !== 'pending') return
    const interval = window.setInterval(() => { void loadStatus().catch(() => setError('QQ 登录状态刷新失败。')) }, 3000)
    return () => window.clearInterval(interval)
  }, [status?.login_state])

  const run = async (action: QQLoginAction) => {
    if (!authorized) return
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await api.runQQLoginAction(action, { confirm_phrase: CONFIRMATIONS[action], request_id: `qq-${action}-${Date.now()}` })
      setStatus(result.status)
      setAuthorized(false)
      if (result.status.qr_available) await loadQr()
      else clearQr()
      setNotice(result.result === 'success' ? '操作已记录。' : '运行时当前不可用。')
    } catch {
      setError('QQ 登录请求未完成。')
    } finally { setBusy(false) }
  }

  const startAndPrepare = async () => {
    if (!authorized) return
    setBusy(true); setError(''); setNotice('')
    try {
      const started = await api.runQQLoginAction('start', { confirm_phrase: CONFIRMATIONS.start, request_id: `qq-start-${Date.now()}` })
      const result = started.status.runtime_available
        ? await api.runQQLoginAction('prepare', { confirm_phrase: CONFIRMATIONS.prepare, request_id: `qq-prepare-${Date.now()}` })
        : started
      setStatus(result.status)
      if (result.status.qr_available) await loadQr()
      else clearQr()
      setNotice(result.status.qr_available ? '请使用手机 QQ 扫描二维码。' : '运行时当前不可用。')
    } catch {
      setError('QQ 登录请求未完成。')
    } finally {
      setAuthorized(false)
      setBusy(false)
    }
  }

  const openNapCatUi = async () => {
    const popup = window.open('', '_blank')
    try {
      const { token } = await api.getQQLoginWebUiToken()
      if (popup) popup.location.href = `/webui/?token=${encodeURIComponent(token)}`
      else window.location.href = `/webui/?token=${encodeURIComponent(token)}`
    } catch {
      popup?.close()
      setError('NapCat UI 暂时无法打开。')
    }
  }

  const saveQQCard = async () => {
    if (!qqCardId) return
    setBusy(true); setError(''); setNotice('')
    try {
      const binding = await api.setQQDefault(qqCardId)
      setQqCardId(binding.card_id)
      setNotice('QQ 对话角色卡已生效。')
    } catch {
      setError('QQ 对话角色卡保存失败。')
    } finally {
      setBusy(false)
    }
  }

  const savePolicy = async (patch: Partial<QQRuntimePolicy>) => {
    if (!policy) return
    setPolicyBusy(true); setError(''); setNotice('')
    try {
      const next = await api.updateQQRuntimePolicy({
        ...patch,
        confirm_phrase: 'UPDATE QQ SAFETY POLICY',
        request_id: `qq-policy-${Date.now()}`,
      })
      setPolicy(next)
      setNotice('QQ 安全策略已保存；实际能力仍受环境级安全开关约束。')
    } catch {
      setError('QQ 安全策略保存失败。')
    } finally { setPolicyBusy(false) }
  }

  const startBinding = async () => {
    setBusy(true); setError(''); setNotice('')
    try {
      const created = await api.createQQBindingChallenge()
      setChallengeId(created.challenge_id)
      setChallengeCode(created.one_time_code)
      setChallengeState(await api.getQQBindingChallenge(created.challenge_id))
    } catch {
      setError('QQ 身份绑定挑战创建失败。')
    } finally { setBusy(false) }
  }

  const confirmBinding = async () => {
    if (!challengeId) return
    setBusy(true); setError('')
    try {
      setBinding(await api.confirmQQBinding(challengeId, {
        confirm_phrase: 'CONFIRM QQ IDENTITY BINDING',
        request_id: `qq-bind-${Date.now()}`,
      }))
      setChallengeCode('')
      setChallengeState(await api.getQQBindingChallenge(challengeId))
      setNotice('QQ 身份绑定已确认。')
    } catch {
      setError('QQ 身份绑定确认失败。')
    } finally { setBusy(false) }
  }

  const unbind = async () => {
    setBusy(true); setError('')
    try {
      setBinding(await api.revokeQQBinding({
        confirm_phrase: 'UNBIND QQ IDENTITY',
        request_id: `qq-unbind-${Date.now()}`,
      }))
      setNotice('QQ 身份共享权限已撤销。')
    } catch {
      setError('QQ 身份解绑失败。')
    } finally { setBusy(false) }
  }

  const simulate = async (messageType: 'private' | 'group') => {
    const event: Record<string, unknown> = {
      post_type: 'message',
      self_id: '1900000000',
      message_type: messageType,
      user_id: '1900000001',
      message_id: '1',
      sender: { nickname: 'synthetic-user' },
      message: messageType === 'private'
        ? 'R13-09 isolated simulation'
        : [
          { type: 'at', data: { qq: '1900000000' } },
          { type: 'text', data: { text: 'R13-09 isolated group simulation' } },
        ],
    }
    try {
      setSimulation(await api.simulateQQEvent(event))
    } catch {
      setError('固定目标模拟未完成。')
    }
  }

  return <section className="qq-login-panel" aria-label="QQ 登录">
    <div><p className="eyebrow">仅管理员 · 临时二维码</p><h3>QQ 登录</h3><p>管理员可在此进行 QQ 接入和扫码登录。凭证不会展示，关键操作会记录审计。</p></div>
    {error && <p role="alert" className="error-banner">{error}</p>}
    {notice && <p role="status" className="debug-status">{notice}</p>}
    <div className="qq-login-grid">
      <dl className="qq-login-status"><dt>代理服务</dt><dd>{statusLabel(status?.broker_state)}</dd><dt>运行时</dt><dd>{statusLabel(status?.state)}</dd><dt>登录</dt><dd>{statusLabel(status?.login_state)}</dd><dt>测试发送</dt><dd>{statusLabel(status?.test_send_state)}</dd></dl>
      <div className="qq-login-actions">
        <label className="debug-checkbox"><input aria-label="已授权本次 QQ 操作" type="checkbox" checked={authorized} onChange={event => setAuthorized(event.target.checked)} disabled={busy} />我已确认并授权本次 QQ 操作</label>
        <div><button type="button" onClick={() => void startAndPrepare()} disabled={busy || !authorized}>启动并显示二维码</button><button type="button" onClick={() => void openNapCatUi()} disabled={busy || !status?.runtime_available}>打开 NapCat UI</button><button type="button" onClick={() => void run('stop')} disabled={busy || !authorized || !status?.runtime_available}>停止运行时</button><button type="button" onClick={() => void run('prepare')} disabled={busy || !authorized || !status?.runtime_available}>重新生成二维码</button><button type="button" onClick={() => void run('cancel')} disabled={busy || !authorized || status?.login_state !== 'pending'}>取消登录</button><button type="button" onClick={() => void run('test_send')} disabled={busy || !authorized || !status?.test_send_available}>测试发送</button></div>
      </div>
      <div className="qq-qr" aria-live="polite">{qrUrl ? <img src={qrUrl} alt="QQ 登录二维码" /> : <p className="status-copy">二维码仅在准备登录后于此会话内显示。</p>}</div>
    </div>
    <div className="qq-login-actions" aria-label="QQ 对话角色卡">
      <label>QQ 对话角色卡
        <select value={qqCardId} onChange={event => setQqCardId(event.target.value)} disabled={busy || cards.length === 0}>
          <option value="">请选择角色卡</option>
          {cards.map(card => <option key={card.card_id} value={card.card_id}>{card.name}{card.status === 'draft' ? '（草稿）' : ''}</option>)}
        </select>
      </label>
      <button type="button" onClick={() => void saveQQCard()} disabled={busy || !qqCardId}>保存 QQ 对话角色卡</button>
      <p className="status-copy">当前选择会直接用于 QQ 新消息的角色设定；群聊可在角色卡库配置单独覆盖。</p>
    </div>
    <section className="qq-safety-controls" aria-label="QQ 安全策略">
      <h3>QQ 安全策略</h3>
      {policy ? <>
        <p>有效模型模式：{policy.effective_chat_mode} · 群聊：{policy.effective_group_chat_enabled ? '开启' : '关闭'} · 外发：{policy.effective_outbound_enabled ? '开启' : '关闭'}</p>
        <label>模型模式
          <select value={policy.chat_mode} disabled={policyBusy} onChange={event => void savePolicy({ chat_mode: event.target.value as QQRuntimePolicy['chat_mode'] })}>
            <option value="LOCAL_ONLY">仅本地</option><option value="EXTERNAL_ONLY">仅外部</option><option value="HYBRID_AGENT">混合</option>
          </select>
        </label>
        <label><input type="checkbox" checked={policy.group_chat_enabled} disabled={policyBusy} onChange={event => void savePolicy({ group_chat_enabled: event.target.checked })} />启用群聊（需环境开关、群白名单及 @机器人）</label>
        <label><input type="checkbox" checked={policy.external_analysis_enabled} disabled={policyBusy} onChange={event => void savePolicy({ external_analysis_enabled: event.target.checked })} />允许外部分析（仍需环境授权与模型预算）</label>
        <label><input type="checkbox" checked={policy.outbound_enabled} disabled={policyBusy} onChange={event => void savePolicy({ outbound_enabled: event.target.checked })} />允许外发（仍需环境授权和 NapCat 配置）</label>
        <label><input type="checkbox" checked={policy.emergency_stop} disabled={policyBusy} onChange={event => void savePolicy({ emergency_stop: event.target.checked })} />紧急停止（阻止新推理与外发）</label>
        <label>每日回复上限
          <input type="number" min={1} max={5000} value={policy.daily_reply_limit} disabled={policyBusy} onChange={event => setPolicy({ ...policy, daily_reply_limit: Number(event.target.value) })} />
        </label>
        <label>每分钟回复上限
          <input type="number" min={1} max={100} value={policy.per_minute_reply_limit} disabled={policyBusy} onChange={event => setPolicy({ ...policy, per_minute_reply_limit: Number(event.target.value) })} />
        </label>
        <button type="button" disabled={policyBusy} onClick={() => void savePolicy({ daily_reply_limit: policy.daily_reply_limit, per_minute_reply_limit: policy.per_minute_reply_limit })}>保存回复限额</button>
      </> : <p>安全策略加载中。</p>}
    </section>
    <QQOperationsPanel api={api} policy={policy} onPolicy={setPolicy} />
    <section className="qq-safety-controls" aria-label="QQ 身份绑定">
      <h3>Web 与 QQ 身份绑定</h3>
      <p>{binding?.is_bound ? `已绑定 ${binding.qq_subject_masked ?? ''}` : '未绑定'}。绑定仅关联稳定 QQ 身份，不会开放个人记忆或知识库。</p>
      <button type="button" disabled={busy} onClick={() => void startBinding()}>创建 10 分钟绑定码</button>
      {challengeCode && <div role="status"><p>请在 QQ 私聊机器人发送：<code>/bind {challengeCode}</code></p><p>此码仅显示一次；随后在此页面确认。</p></div>}
      {challengeState && <p>挑战状态：{challengeState.state} {challengeState.qq_subject_masked ?? ''}</p>}
      {challengeState?.state === 'waiting_for_web_confirmation' && <button type="button" disabled={busy} onClick={() => void confirmBinding()}>确认绑定</button>}
      {binding?.is_bound && <button type="button" disabled={busy} onClick={() => void unbind()}>撤销绑定</button>}
    </section>
    <section className="qq-safety-controls" aria-label="QQ 隔离模拟">
      <h3>固定目标隔离模拟</h3>
      <p>只评估适配与策略；不触发模型、不连接 NapCat、不发送消息。</p>
      <button type="button" onClick={() => void simulate('private')}>模拟私聊</button>
      <button type="button" onClick={() => void simulate('group')}>模拟群聊</button>
      {simulation && <p role="status">{simulation.action} · 回复 {simulation.allow_reply ? '允许进入处理' : '已阻止'} · 模型触发 {String(simulation.trigger_model)} · 记忆范围 {simulation.memory_scope} · {simulation.reason}</p>}
    </section>
    <section className="qq-safety-controls" aria-label="QQ 消息事件">
      <h3>近期消息事件（脱敏）</h3>
      {events.map(item => <p key={item.event_id}>{item.message_type ?? '未知'} · {item.user_id_masked} · {item.status} · {item.outbound_status ?? '未外发'} · {item.failure_category ?? ''}{item.trigger_reason ? ` · 触发 ${item.trigger_reason}` : ''}{item.model_provider ? ` · 模型 ${item.model_provider}` : ''}{item.reply_preview ? ` · ${item.reply_preview}` : ''}</p>)}
      {events.length === 0 && <p>暂无 QQ 消息事件。</p>}
    </section>
  </section>
}