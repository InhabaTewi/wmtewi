import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiClient } from './api'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('ApiClient', () => {
  it('uses the stored bearer token for user-session requests', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'user-token', vi.fn())

    await expect(client.listSessions()).resolves.toEqual([])

    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/user/sessions')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer user-token')
  })

  it('creates a personal memory through the authenticated personal-memory API', async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({ id: 'memory-1' }, { status: 201 }))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'user-token', vi.fn())

    await client.createPersonalMemory('stable_fact', 'My cat is named CalciteMoth')

    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/user/memory')
    expect(init.method).toBe('POST')
    expect(init.body).toBe(JSON.stringify({ type: 'stable_fact', content: 'My cat is named CalciteMoth' }))
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer user-token')
  })

  it('uses the user runtime and authenticated, bodyless speech endpoint under the configured base', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json({ enabled: false }))
      .mockResolvedValueOnce(Response.json({ segments: [{ index: 0, audio_base64: 'AP8=' }], count: 1 }))
      .mockResolvedValueOnce(Response.json({ detail: '语音不可用' }, { status: 503 }))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'user-token', vi.fn(), '/tewi')

    await expect(client.getUserModelRuntime()).resolves.toEqual({ enabled: false })
    const speech = await client.messageSpeech('a/b', 'm?')
    expect(speech.count).toBe(1)
    expect(speech.segments).toEqual([{ index: 0, audio_base64: 'AP8=' }])
    expect(fetchMock.mock.calls[0][0]).toBe('/tewi/user/model-runtime')
    const [path, init] = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(path).toBe('/tewi/user/sessions/a%2Fb/messages/m%3F/speech')
    expect(init.method).toBe('POST')
    expect(init.body).toBeUndefined()
    for (const [, options] of fetchMock.mock.calls) {
      expect(new Headers(options.headers).get('Authorization')).toBe('Bearer user-token')
    }
    await expect(client.messageSpeech('a', 'm')).rejects.toMatchObject({ status: 503, message: '语音不可用' })
  })

  it('sends development login without an authorization header', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ access_token: 'opaque', token_type: 'bearer', expires_at: '', user: {} }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'user-token', vi.fn())

    await client.devLogin('dev-user')

    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/auth/dev-login')
    expect(new Headers(init.headers).get('Authorization')).toBeNull()
    expect(init.body).toBe(JSON.stringify({ username: 'dev-user', display_name: undefined, admin: false }))
  })

  it('clears local auth state after a 401 response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'Unauthorized' }), { status: 401 }))
    const onUnauthorized = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'expired-token', onUnauthorized)

    await expect(client.getCurrentUser()).rejects.toMatchObject({ status: 401 })
    expect(onUnauthorized).toHaveBeenCalledOnce()
  })

  it('reports a connection failure without exposing transport details', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network stack detail')))
    const client = new ApiClient(() => 'user-token', vi.fn())

    await expect(client.listSessions()).rejects.toMatchObject({ status: 0, message: '连接失败' })
  })

  it('uses bearer authentication for admin requests and preserves a forbidden response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'Administrator access required' }), { status: 403 }))
    vi.stubGlobal('fetch', fetchMock)
    const onUnauthorized = vi.fn()
    const client = new ApiClient(() => 'admin-token', onUnauthorized)

    await expect(client.getAdminOverview()).rejects.toMatchObject({ status: 403 })

    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/admin/overview')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer admin-token')
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('requests safe Dialogue Lab registry and overview projections with the user token', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([]), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ capability_count: 0 }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'admin-token', vi.fn())

    await client.getDialogueLabCapabilities()
    await client.getDialogueLabOverview()

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/admin/dialogue-lab/capabilities',
      '/admin/dialogue-lab/overview',
    ])
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get('Authorization')).toBe('Bearer admin-token')
  })

  it('builds bounded memory workspace filter queries without persisting response content', async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({}), { status: 200 })))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'admin-token', vi.fn())

    await client.getMemoryWorkspace({ scope: 'group', semantic_type: 'preference', keyword: 'tea time', limit: 20, page: 2 })

    expect(fetchMock.mock.calls[0][0]).toBe('/admin/dialogue-lab/memory-workspace?scope=group&semantic_type=preference&keyword=tea+time&limit=20&page=2')
  })

  it('uses atom-only safe edit, delete, and clear-preview contracts without logging payloads', async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({}), { status: 200 })))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'admin-token', vi.fn())

    await client.getMemoryEditSchema('atom', 'atom-1')
    await client.patchMemoryRecord('atom', 'atom-1', { expected_record_hash: 'a'.repeat(64), confirm: 'EDIT_MEMORY_RECORD', payload: { content: 'safe replacement' } })
    await client.getMemoryDeleteSchema('atom', 'atom-1')
    await client.deleteMemoryRecord('atom', 'atom-1', { expected_record_hash: 'b'.repeat(64), confirm: 'DELETE_MEMORY_RECORD', reason: 'incorrect memory' })
    await client.getMemoryClearPreview({ view_type: 'atom', scope: 'group', include_turns: false, include_training_examples: false })
    await client.listMemoryRecordRevisions('atom', 'atom-1')
    await client.listMemoryAuditEvents({ view_type: 'atom', record_id: 'atom-1' })

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/admin/dialogue-lab/memory-workspace/atom/atom-1/edit-schema',
      '/admin/dialogue-lab/memory-workspace/atom/atom-1',
      '/admin/dialogue-lab/memory-workspace/atom/atom-1/delete-schema',
      '/admin/dialogue-lab/memory-workspace/atom/atom-1',
      '/admin/dialogue-lab/memory-workspace/clear-preview',
      '/admin/dialogue-lab/memory-workspace/atom/atom-1/revisions',
      '/admin/dialogue-lab/memory-workspace/audit?view_type=atom&record_id=atom-1',
    ])
    expect(fetchMock.mock.calls[1][1].body).toBe(JSON.stringify({ expected_record_hash: 'a'.repeat(64), confirm: 'EDIT_MEMORY_RECORD', payload: { content: 'safe replacement' } }))
    expect(fetchMock.mock.calls[3][1].body).toBe(JSON.stringify({ expected_record_hash: 'b'.repeat(64), confirm: 'DELETE_MEMORY_RECORD', reason: 'incorrect memory' }))
    expect(fetchMock.mock.calls[4][1].body).toBe(JSON.stringify({ view_type: 'atom', scope: 'group', include_turns: false, include_training_examples: false }))
  })

  it('builds admin dialogue-debug session, clear, and send requests with the user token', async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({}), { status: 200 })))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'admin-token', vi.fn())

    await client.listDebugSessions()
    await client.getDebugSession('debug-1')
    await client.createDebugSession({ scope: 'dialogue-debug', card_id: 'safe-card' })
    await client.switchDebugSessionCard('debug-1', { card_id: null })
    await client.clearDebugSession('debug-1', { confirm: 'CLEAR_DEBUG_SESSION' })
    await client.sendDebugMessage('debug-1', { content: 'safe message', provider_override: 'external-openai', model_override: 'approved-model', raw_debug: true })

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/admin/dialogue-lab/debug-sessions',
      '/admin/dialogue-lab/debug-sessions/debug-1',
      '/admin/dialogue-lab/debug-sessions',
      '/admin/dialogue-lab/debug-sessions/debug-1/switch-card',
      '/admin/dialogue-lab/debug-sessions/debug-1/clear',
      '/admin/dialogue-lab/debug-sessions/debug-1/messages',
    ])
    expect(new Headers(fetchMock.mock.calls[5][1].headers).get('Authorization')).toBe('Bearer admin-token')
  })

  it('builds authenticated Search Gateway query, projection, and dry-run requests', async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify([]), { status: 200 })))
    vi.stubGlobal('fetch', fetchMock)
    const client = new ApiClient(() => 'admin-token', vi.fn())

    await client.runSearchQuery({ query: 'safe query', mode: 'official_lookup', use_cache: true })
    await client.listSearchCache()
    await client.listSearchEvidence()
    await client.getSearchEvidenceDetail('evidence-safe')
    await client.listSearchSources()
    await client.listSearchCrawlTasks()
    await client.runDueCrawlTasksDryRun()

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/admin/dialogue-lab/search/query',
      '/admin/dialogue-lab/search/cache',
      '/admin/dialogue-lab/search/evidence',
      '/admin/dialogue-lab/search/evidence/evidence-safe',
      '/admin/dialogue-lab/search/sources',
      '/admin/dialogue-lab/search/crawl-tasks',
      '/admin/dialogue-lab/search/crawl-tasks/run-due-dry-run',
    ])
    expect(fetchMock.mock.calls[0][1].body).toBe(JSON.stringify({ query: 'safe query', mode: 'official_lookup', use_cache: true }))
    expect(new Headers(fetchMock.mock.calls[6][1].headers).get('Authorization')).toBe('Bearer admin-token')
  })
})