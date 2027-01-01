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
          workers: [{ worker_id: 'worker-1', status: 'ONLINE', effective_status: 'ONLINE', enabled: true, capabilities: ['llm.inference'], gpu_name: 'NVIDIA RTX 5090', gpu_count: 1, vram_total_mb: 32768, vram_used_mb: 4096, gpu_utilization_percent: 12.5, loaded_model: 'model', current_task_id: null, service_version: 'wmtewi.gpu-pool.v1', last_error_category: null, last_heartbeat_at: null, last_seen_at: null }],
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

  it('renders worker runtime state: enabled, GPU, VRAM, and loaded model', () => {
    const markup = renderToStaticMarkup(
      <AdminDashboard
        data={{
          overview: {
            readiness: { status: 'ready' },
            provider_mode: 'cloud',
            worker_statuses: { ONLINE: 1 },
            session_count: 0,
            message_count: 0,
            knowledge_document_count: 0,
            memory_count: 0,
            persona_count: 0,
            user_count: 0,
            trace_count: 0,
            queue: { QUEUED: 0 },
          },
          provider: { mode: 'cloud', readiness: 'healthy', cloud_configured: true, local_worker_enabled: true, fallback_enabled: false },
          workers: [{ worker_id: 'rtx5090-01', status: 'ONLINE', effective_status: 'ONLINE', enabled: true, capabilities: ['llm.inference'], gpu_name: 'NVIDIA RTX 5090', gpu_count: 1, vram_total_mb: 32768, vram_used_mb: 4096, gpu_utilization_percent: 12.5, loaded_model: 'qwen-test', current_task_id: null, service_version: 'wmtewi.gpu-pool.v1', last_error_category: null, last_heartbeat_at: null, last_seen_at: null }],
          knowledge: [],
          memory: [],
          persona: [],
          sessions: [],
          traces: [],
        }}
      />,
    )

    const updated = renderToStaticMarkup(
      <AdminDashboard
        data={{
          overview: {
            readiness: { status: 'ready' },
            provider_mode: 'cloud',
            worker_statuses: { ONLINE: 1 },
            session_count: 0,
            message_count: 0,
            knowledge_document_count: 0,
            memory_count: 0,
            persona_count: 0,
            user_count: 0,
            trace_count: 0,
            queue: { QUEUED: 0 },
          },
          provider: { mode: 'cloud', readiness: 'healthy', cloud_configured: true, local_worker_enabled: true, fallback_enabled: false },
          workers: [{ worker_id: 'r13-06-web-01', status: 'ONLINE', effective_status: 'ONLINE', enabled: true, capabilities: ['llm.inference', 'tts'], capability_statuses: { 'llm.inference': 'available', tts: 'available' }, gpu_name: 'NVIDIA GeForce RTX 5090', gpu_count: 1, vram_total_mb: 32607, vram_used_mb: 3148, gpu_utilization_percent: 0, loaded_model: null, current_task_id: null, service_version: 'wmtewi.gpu-pool.v1', last_error_category: null, last_heartbeat_at: null, last_seen_at: null }],
          knowledge: [],
          memory: [],
          persona: [],
          sessions: [],
          traces: [],
        }}
      />,
    )

    expect(markup).toContain('rtx5090-01')
    expect(markup).toContain('已启用')
    expect(markup).toContain('NVIDIA RTX 5090')
    expect(markup).toContain('32768 MB')
    expect(markup).toContain('qwen-test')
    expect(markup).toContain('llm.inference')
    expect(updated).toContain('r13-06-web-01')
    expect(updated).toContain('待命（按需加载）')
  })
})