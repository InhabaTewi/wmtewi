import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { QQOperationsPanel } from './QQOperationsPanel'

describe('QQOperationsPanel', () => {
  it('shows batch controls from policy and never claims a real QQ login', () => {
    const policy = {
      chat_mode: 'LOCAL_ONLY', effective_chat_mode: 'LOCAL_ONLY', group_chat_enabled: true, effective_group_chat_enabled: true,
      external_analysis_enabled: false, effective_external_analysis_enabled: false, outbound_enabled: true, effective_outbound_enabled: true,
      emergency_stop: false, daily_reply_limit: 100, per_minute_reply_limit: 10, batch_window_ms: 1500, batch_max_wait_ms: 4000,
      batch_max_items: 5, inference_enabled: true, updated_at: '2027-01-05T00:00:00Z',
    } as const
    const markup = renderToStaticMarkup(<QQOperationsPanel api={{} as never} policy={policy} onPolicy={() => undefined} />)

    expect(markup).toContain('连续消息合并')
    expect(markup).toContain('群聊回复规则')
    expect(markup).toContain('消息处理轨迹')
    expect(markup).not.toContain('已登录')
  })
})
