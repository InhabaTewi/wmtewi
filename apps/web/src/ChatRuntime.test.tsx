import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ChatRuntimeControls } from './ChatRuntime'
import type { ChatRuntime } from './useChatRuntime'

describe('ChatRuntimeControls', () => {
  it('displays standby on-demand label, GPU summary, and loaded model when available', () => {
    const chat: ChatRuntime = {
      runtime: {
        enabled: true,
        modes: ['LOCAL_ONLY', 'EXTERNAL_ONLY', 'HYBRID_AGENT'],
        default_mode: 'LOCAL_ONLY',
        models: [
          { model_type: 'llm', state: 'REGISTERED', active_requests: 0, available: true },
          { model_type: 'tts', state: 'READY', active_requests: 0, available: true },
        ],
        queue_depth: 0,
        external_analysis_allowed: false,
        gpu: {
          name: 'NVIDIA GeForce RTX 5090',
          total_mib: 32607,
          used_mib: 3148,
          free_mib: 28954,
        },
      },
      options: { model_mode: 'LOCAL_ONLY', allow_external_analysis: false },
      select: () => {},
      error: '',
      refresh: () => {},
      speech: null,
      speak: async () => {},
      generating: false,
    }

    const markup = renderToStaticMarkup(<ChatRuntimeControls chat={chat} sending={false} />)
    expect(markup).toContain('llm REGISTERED 待命（按需加载）')
    expect(markup).toContain('tts READY 就绪')
    expect(markup).toContain('NVIDIA GeForce RTX 5090')
    expect(markup).toContain('3148/32607 MiB')
  })
})
