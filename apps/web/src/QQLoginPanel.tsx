import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { ApiClient, CharacterCard, QQLoginAction, QQLoginStatus } from './api'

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
  const loadQr = async () => {
    const blob = await api.getQQLoginQr()
    clearQr()
    const nextUrl = URL.createObjectURL(blob)
    qrUrlRef.current = nextUrl
    setQrUrl(nextUrl)
  }

  useEffect(() => {
    void loadStatus().catch(reportLoadError)
    void Promise.all([api.listCards(), api.listCardBindings()]).then(([nextCards, bindings]) => {
      setCards(nextCards.filter(card => card.status !== 'archived'))
      setQqCardId(bindings.find(binding => binding.scope === 'qq-default')?.card_id ?? '')
    }).catch(() => setError('QQ 角色卡配置加载失败。'))
    return () => {
      if (qrUrlRef.current) URL.revokeObjectURL(qrUrlRef.current)
      qrUrlRef.current = null
    }
  }, [])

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
  </section>
}