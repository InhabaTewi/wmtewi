import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { AdminDashboard } from './AdminView'

describe('AdminDashboard', () => {
  it('renders overview, provider, workers, and read-only summaries from safe mock data', () => {
    const markup = renderToStaticMarkup(
      <AdminDashboard
        data={{
          overview: {
            readiness: { status: 'ready' },
            provider_mode: 'cloud',
            worker_statuses: { ONLINE: 1 },
            session_count: 2,
            message_count: 4,
            knowledge_document_count: 1,
            memory_count: 3,
            persona_count: 1,
            user_count: 1,
            trace_count: 4,
            queue: { QUEUED: 0 },
          },
          provider: { mode: 'cloud', readiness: 'healthy', cloud_configured: true, local_worker_enabled: false, fallback_enabled: false },
          workers: [{ worker_id: 'worker-1', status: 'ONLINE', effective_status: 'ONLINE', capabilities: ['llm.inference'], loaded_model: 'model', last_heartbeat_at: null, last_seen_at: null }],
          knowledge: [],
          memory: [],
          persona: [],
          sessions: [],
          traces: [],
        }}
      />,
    )

    expect(markup).toContain('管理后台')
    expect(markup).toContain('Provider')
    expect(markup).toContain('worker-1')
    expect(markup).toContain('Knowledge')
    expect(markup).toContain('最近 Trace')
  })
})