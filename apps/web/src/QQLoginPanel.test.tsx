import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { QQLoginPanel } from './QQLoginPanel'

describe('QQLoginPanel', () => {
  it('renders authorization-gated admin controls without browser storage', () => {
    const api = {
      getQQLoginStatus: async () => ({ state: 'unavailable', runtime_available: false, login_state: 'unavailable', qr_available: false, expires_at: null, test_send_available: false, broker_state: 'disabled', test_send_state: 'disabled', outbound_enabled: false, public_exposure: false, last_error_category: null }),
      runQQLoginAction: async () => { throw new Error('not called') },
      getQQLoginQr: async () => new Blob(),
    }
    const markup = renderToStaticMarkup(<QQLoginPanel api={api as never} />)

    expect(markup).toContain('QQ 登录')
    expect(markup).toContain('已授权本次 QQ 操作')
    expect(markup).not.toContain('QQ 登录确认短语')
    expect(markup).toContain('停止运行时')
    expect(markup).toContain('二维码仅在准备登录后于此会话内显示。')
    expect(QQLoginPanel.toString()).not.toContain('localStorage')
  })
})