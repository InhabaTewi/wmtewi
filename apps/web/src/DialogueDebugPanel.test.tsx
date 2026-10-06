import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { DebugSendResult } from './api'
import { DebugResult, DialogueDebugPanel, safeContextEntries } from './DialogueDebugPanel'

const result: DebugSendResult = {
  session_id: 'debug-session', trace_id: 'trace-safe', provider: 'deterministic', model_id: 'approved-model', runtime_mode: 'api', assistant_message: 'Safe assistant reply.', timing: { total_chat_ms: 12 }, debug_payload_available: true,
  debug_payload: { context: { recent_message_count: 2, memory_count: 1, system_prompt: 'PRIVATE PROMPT' }, model_messages: { message_count: 3, roles: ['system', 'user'], content_lengths: [12, 20], content_hashes: ['abc', 'def'] } },
}

describe('DialogueDebugPanel', () => {
  it('renders session creation and a disabled composer before selection', () => {
    const markup = renderToStaticMarkup(<DialogueDebugPanel api={{ listDebugSessions: async () => [], listCards: async () => [] } as never} />)
    expect(markup).toContain('Create debug session')
    expect(markup).toContain('Provider override')
    expect(markup).toContain('disabled')
    expect(markup).toContain('Select a debug session')
  })

  it('renders trace, timing, and redacted raw summary fields without unknown secret-like context', () => {
    const markup = renderToStaticMarkup(<DebugResult result={result} includeContext />)
    expect(markup).toContain('trace-safe')
    expect(markup).toContain('total_chat_ms')
    expect(markup).toContain('Content hashes')
    expect(markup).not.toContain('<details open')
    expect(markup).not.toContain('PRIVATE PROMPT')
    expect(markup).not.toContain('system_prompt')
  })

  it('whitelists context summary fields', () => {
    expect(safeContextEntries({ memory_count: 2, system_prompt: 'private', api_key: 'private' })).toEqual([['memory_count', '2']])
  })
})