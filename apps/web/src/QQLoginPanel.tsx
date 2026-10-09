import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { ApiClient, QQLoginAction, QQLoginStatus } from './api'

const CONFIRMATIONS: Record<QQLoginAction, string> = {
  start: 'START QQ LOGIN RUNTIME',
  stop: 'STOP QQ LOGIN RUNTIME',
  prepare: 'PREPARE QQ LOGIN',
  cancel: 'CANCEL QQ LOGIN',
  test_send: 'SEND QQ CANARY TEST',
}

export function QQLoginPanel({ api }: { api: ApiClient }) {
  const [status, setStatus] = useState<QQLoginStatus | null>(null)
  const [confirmation, setConfirmation] = useState('')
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
    if (!nextStatus.qr_available) clearQr()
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
    if (confirmation !== CONFIRMATIONS[action]) return
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await api.runQQLoginAction(action, { confirm_phrase: confirmation, request_id: `qq-${action}-${Date.now()}` })
      setStatus(result.status)
      setConfirmation('')
      if (result.status.qr_available) await loadQr()
      else clearQr()
      setNotice(result.result === 'success' ? '操作已记录。' : '运行时当前不可用。')
    } catch {
      setError('QQ 登录请求未完成。')
    } finally { setBusy(false) }
  }

  const required = status?.login_state === 'pending' ? CONFIRMATIONS.cancel : status?.runtime_available ? CONFIRMATIONS.prepare : CONFIRMATIONS.start
  return <section className="qq-login-panel" aria-label="QQ 登录">
    <div><p className="eyebrow">Admin only · Ephemeral QR</p><h3>QQ 登录</h3><p>管理员可在此进行 QQ 接入和扫码登录。凭证不会展示，关键操作会记录审计。</p></div>
    {error && <p role="alert" className="error-banner">{error}</p>}
    {notice && <p role="status" className="debug-status">{notice}</p>}
    <div className="qq-login-grid">
      <dl className="qq-login-status"><dt>Broker</dt><dd>{status?.broker_state ?? 'loading'}</dd><dt>运行时</dt><dd>{status?.state ?? 'loading'}</dd><dt>登录</dt><dd>{status?.login_state ?? 'loading'}</dd><dt>测试发送</dt><dd>{status?.test_send_state === 'not_configured' ? '未配置' : status?.test_send_state ?? 'loading'}</dd></dl>
      <div className="qq-login-actions">
        <label>确认操作<input aria-label="QQ login confirmation" value={confirmation} onChange={event => setConfirmation(event.target.value)} placeholder={required} maxLength={128} disabled={busy} /></label>
        <div><button type="button" onClick={() => void run('start')} disabled={busy || confirmation !== CONFIRMATIONS.start}>启动运行时</button><button type="button" onClick={() => void run('stop')} disabled={busy || confirmation !== CONFIRMATIONS.stop || !status?.runtime_available}>停止运行时</button><button type="button" onClick={() => void run('prepare')} disabled={busy || confirmation !== CONFIRMATIONS.prepare || !status?.runtime_available}>准备登录</button><button type="button" onClick={() => void run('cancel')} disabled={busy || confirmation !== CONFIRMATIONS.cancel || status?.login_state !== 'pending'}>取消登录</button><button type="button" onClick={() => void run('test_send')} disabled={busy || confirmation !== CONFIRMATIONS.test_send || !status?.test_send_available}>测试发送</button></div>
      </div>
      <div className="qq-qr" aria-live="polite">{qrUrl ? <img src={qrUrl} alt="QQ 登录二维码" /> : <p className="status-copy">二维码仅在准备登录后于此会话内显示。</p>}</div>
    </div>
  </section>
}