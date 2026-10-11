import type { DebugSendPayload, DebugSendResult, DebugSession, DebugSessionClearPayload, DebugSessionCreatePayload, DebugSessionDetail, DebugSessionSwitchCardPayload } from './api/dialogueLabDebug'
import type { SearchCacheEntry, SearchCrawlDryRun, SearchCrawlTask, SearchEvidence, SearchQueryPayload, SearchQueryResult, SearchSource } from './api/dialogueLabSearch'
import type { PasswordLoginPayload } from './api/auth'

export type { DebugSendPayload, DebugSendResult, DebugSession, DebugSessionClearPayload, DebugSessionCreatePayload, DebugSessionDetail, DebugSessionSwitchCardPayload } from './api/dialogueLabDebug'
export type { SearchCacheEntry, SearchCrawlDryRun, SearchCrawlTask, SearchEvidence, SearchMode, SearchQueryPayload, SearchQueryResult, SearchSource } from './api/dialogueLabSearch'
export type { PasswordLoginPayload } from './api/auth'

export type User = {
  id: string
  display_name: string
  username: string | null
  auth_type: string
  is_active: boolean
  is_admin: boolean
  role: 'admin' | 'operator' | 'editor' | 'viewer'
  permissions: string[]
}

export type ManagedUser = {
  id: string
  username: string | null
  display_name: string
  role: 'admin' | 'operator' | 'editor' | 'viewer'
  enabled: boolean
  created_at: string
  updated_at: string
  last_login_at: string | null
}

export type AuthToken = {
  access_token: string
  token_type: 'bearer'
  expires_at: string
  user: User
}

export type ChatSession = {
  id: string
  channel: string
  title: string | null
  created_at: string
  updated_at: string
}

export type ChatMessage = {
  id: string
  role: 'user' | 'assistant' | string
  content: string
  trace_id: string | null
  created_at: string
}

export type SendMessageResult = {
  session_id: string
  user_message: ChatMessage
  assistant_message: ChatMessage
  trace_id: string
  provider: string
  runtime_mode: 'local' | 'api'
}

export type AdminOverview = {
  readiness: Record<string, string>
  provider_mode: string
  worker_statuses: Record<string, number>
  session_count: number
  message_count: number
  knowledge_document_count: number
  memory_count: number
  persona_count: number
  user_count: number
  trace_count: number
  queue: Record<string, number>
}

export type AdminWorker = {
  worker_id: string
  status: string
  effective_status: string
  capabilities: string[]
  loaded_model: string | null
  last_heartbeat_at: string | null
  last_seen_at: string | null
}

export type AdminProvider = {
  mode: string
  readiness: 'healthy' | 'degraded' | 'unavailable'
  cloud_configured: boolean
  local_worker_enabled: boolean
  fallback_enabled: boolean
}

export type AdminKnowledge = {
  id: string
  source_uri: string
  version: number
  is_active: boolean
  chunk_count: number
  preview: string
  created_at: string
  updated_at: string
}

export type AdminMemory = {
  id: string
  type: string
  scope: string
  confirmed: boolean
  preview: string
  created_at: string
  updated_at: string
}

export type AdminPersona = {
  id: string
  persona_id: string
  display_name: string
  version: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export type AdminSession = {
  id: string
  channel: string
  owner_user_id: string | null
  owner_display_name: string | null
  title: string | null
  message_count: number
  last_message_preview: string | null
  updated_at: string
}

export type AdminTrace = {
  id: string
  provider: string | null
  final_provider: string | null
  runtime_mode: string | null
  fallback_attempted: boolean
  timing: Record<string, number | null>
  created_at: string
}

export type DialogueLabCapability = {
  id: string
  title: string
  domain: string
  legacy_baseline: string
  new_enhancement: string
  status: string
  target_stage: string
  risk_level: string
  enabled: boolean
  requires_admin: boolean
  destructive: boolean
  redaction_required: boolean
}

export type QQLoginStatus = {
  state: 'unavailable' | 'not_configured' | 'stopped' | 'starting' | 'ready' | 'login_pending' | 'authenticated' | 'failed'
  runtime_available: boolean
  login_state: 'unavailable' | 'idle' | 'pending' | 'authenticated' | 'expired' | 'failed'
  qr_available: boolean
  expires_at: string | null
  test_send_available: boolean
  broker_state: 'disabled' | 'unavailable' | 'healthy'
  test_send_state: 'disabled' | 'not_configured' | 'ready'
  outbound_enabled: boolean
  public_exposure: boolean
  last_error_category: string | null
}

export type QQLoginAction = 'start' | 'stop' | 'prepare' | 'cancel' | 'test_send'

export type QQLoginActionResult = {
  action: QQLoginAction
  result: 'success' | 'rejected' | 'failed' | 'unavailable'
  request_id: string
  confirmation_matched: boolean
  status: QQLoginStatus
}

export type DialogueLabOverview = {
  readiness: Record<string, string>
  capability_count: number
  enabled_count: number
  planned_count: number
  persona_count: number
  memory_count: number
  knowledge_document_count: number
  trace_count: number
  session_count: number
}

export type PromptSummary = { length: number; sha256: string; updated_at: string | null }
export type CharacterCard = { card_id: string; name: string; nickname: string | null; creator: string | null; version: string; description: string; personality: string; scenario: string; greetings: string[]; greetings_group_only: string[]; notes: string; tags: string[]; message_examples: string[]; metadata: Record<string, unknown>; extensions: Record<string, unknown>; provider_override: string | null; model_override: string | null; speech_config: Record<string, unknown>; vrm_config: Record<string, unknown>; live2d_config: Record<string, unknown>; status: 'draft' | 'published' | 'archived'; is_default_debug: boolean; is_default_bot: boolean; system_prompt: PromptSummary; post_history_instructions: PromptSummary; updated_at: string }
export type CharacterCardDetail = { card: CharacterCard; revisions: { revision_number: number; created_at: string; note: string | null }[] }
export type CardWrite = Omit<Partial<CharacterCard>, 'system_prompt' | 'post_history_instructions'> & { card_id?: string; name?: string; system_prompt?: string; post_history_instructions?: string }
export type CardBinding = { scope: string; binding_type: string; target_id: string | null; card_id: string; active_session_id: string | null; updated_at: string }
export type ProviderProfile = { profile_id: string; name: string; description: string | null; status: string; is_active: boolean }
export type MemoryWorkspaceView = 'atoms' | 'timeline' | 'relationships' | 'turns' | 'training_examples'
export type MemoryWorkspaceFilters = { scope?: string; card_id?: string; session_id?: string; user_id?: string; semantic_type?: string; role?: string; source?: string; keyword?: string; limit?: number; page?: number; page_size?: number; view?: MemoryWorkspaceView; sort_by?: string; sort_order?: 'asc' | 'desc' }
export type MemoryWorkspace = {
  summary: { memory_atoms: number; timeline_events: number; relationship_edges: number; raw_turns: number; training_examples: number }
  filters: Record<string, string | number | null>
  atoms: { id: string; semantic_type: string; scope: string; subject_id: string | null; session_id: string | null; source: string; confirmed: boolean; preview: string; created_at: string }[]
  timeline: { id: string; event_type: string; scope: string; preview: string; occurred_at: string }[]
  relationships: { source_id: string; target_id: string; relation: string }[]
  turns: { id: string; session_id: string; role: string; preview: string; created_at: string }[]
  training_examples: { id: string; kind: string; status: string; preview: string; created_at: string }[]
  pagination: { page: number; page_size: number; totals: Record<MemoryWorkspaceView, number> }
  capabilities: { edit: boolean; delete: boolean; clear: boolean; export: boolean }
}
export type MemoryEditView = 'atom' | 'timeline' | 'relationship' | 'turn' | 'training_example'
export type MemoryAtomEditPayload = { semantic_type?: string; content?: string; importance?: number; confidence?: number }
export type MemoryEditSchema = { edit_supported: boolean; reason: string | null; editable_fields: string[]; validation_rules: Record<string, string>; current_record_hash: string | null; safe_current_payload: Record<string, unknown>; destructive: boolean }
export type MemoryEditResult = { record_hash: string; record: Record<string, unknown> }
export type MemoryRevision = { revision_number: number; changed_fields: string[]; record_hash_before: string; record_hash_after: string; edited_at: string; edited_by_user_id: string | null; reason: string | null; safe_before_snapshot: Record<string, unknown>; safe_after_snapshot: Record<string, unknown> }
export type MemoryAuditEvent = { action: string; view_type: string; record_id: string | null; actor_user_id: string | null; scope: string | null; session_id: string | null; result: string; reason: string | null; changed_fields: string[]; created_at: string }
export type MemoryDeleteSchema = { delete_supported: boolean; reason: string | null; view_type: string; record_id: string; current_record_hash: string | null; safe_record_preview: Record<string, unknown>; requires_confirm: boolean; confirm_phrase: string; destructive: boolean; soft_delete: boolean }
export type MemoryDeleteResult = { record_hash: string; record: Record<string, unknown>; soft_delete: boolean }
export type MemoryClearPreviewRequest = { view_type: 'atom'; scope?: string; card_id?: string; session_id?: string; semantic_type?: string; keyword?: string; include_turns: false; include_training_examples: false }
export type MemoryClearPreview = { clear_supported: boolean; preview_only: boolean; matched_counts: Record<string, number>; sample_records: Record<string, unknown>[]; requires_confirm: boolean; confirm_phrase: string; reason: string; target_stage: string }

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

type ApiEnvironment = {
  VITE_API_BASE_URL?: string
  BASE_URL?: string
  DEV?: boolean
}

function normalizeApiBase(value: string | undefined): string {
  const trimmed = value?.trim()
  if (!trimmed || trimmed === '/') return ''
  return `/${trimmed.replace(/^\/+|\/+$/g, '')}`
}

function apiBaseFromPathname(pathname: string | undefined): string {
  return pathname?.startsWith('/tewi/') || pathname === '/tewi' ? '/tewi' : ''
}

export function getApiBase(environment: ApiEnvironment = import.meta.env, pathname = typeof window === 'undefined' ? undefined : window.location.pathname): string {
  const apiBase = normalizeApiBase(environment.VITE_API_BASE_URL)
    || normalizeApiBase(environment.BASE_URL)
    || apiBaseFromPathname(pathname)
  if (apiBase) return apiBase
  if (environment.DEV) return ''
  throw new Error('Production API base could not be resolved')
}

export function apiUrl(path: string, apiBase = getApiBase()): string {
  return `${apiBase.replace(/\/+$/, '')}/${path.replace(/^\/+/, '')}`
}

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown
  authenticated?: boolean
}

export class ApiClient {
  private readonly getAccessToken: () => string | null
  private readonly onUnauthorized: () => void
  private readonly apiBase: string

  constructor(getAccessToken: () => string | null, onUnauthorized: () => void, apiBase = getApiBase()) {
    this.getAccessToken = getAccessToken
    this.onUnauthorized = onUnauthorized
    this.apiBase = apiBase
  }

  devLogin(username: string, displayName?: string, admin = false): Promise<AuthToken> {
    return this.request<AuthToken>('/auth/dev-login', {
      method: 'POST',
      authenticated: false,
      body: { username, display_name: displayName || undefined, admin },
    })
  }

  login(payload: PasswordLoginPayload): Promise<AuthToken> {
    return this.request<AuthToken>('/auth/login', {
      method: 'POST',
      authenticated: false,
      body: payload,
    })
  }

  getCurrentUser(): Promise<User> {
    return this.request<User>('/me')
  }

  logout(): Promise<void> {
    return this.request<void>('/auth/logout', { method: 'POST' })
  }

  listManagedUsers(): Promise<ManagedUser[]> { return this.request('/admin/users') }
  createManagedUser(value: { username: string; display_name: string; role: ManagedUser['role']; initial_password: string; enabled: boolean }): Promise<ManagedUser> { return this.request('/admin/users', { method: 'POST', body: value }) }
  updateManagedUserRole(userId: string, role: ManagedUser['role']): Promise<ManagedUser> { return this.request(`/admin/users/${encodeURIComponent(userId)}/role`, { method: 'PATCH', body: { role, confirm: true } }) }
  updateManagedUserStatus(userId: string, enabled: boolean): Promise<ManagedUser> { return this.request(`/admin/users/${encodeURIComponent(userId)}/status`, { method: 'PATCH', body: { enabled, confirm: true } }) }
  resetManagedUserPassword(userId: string, newPassword: string): Promise<void> { return this.request(`/admin/users/${encodeURIComponent(userId)}/reset-password`, { method: 'POST', body: { new_password: newPassword, revoke_sessions: true, confirm: true } }) }

  listSessions(): Promise<ChatSession[]> {
    return this.request<ChatSession[]>('/user/sessions')
  }

  createSession(): Promise<ChatSession> {
    return this.request<ChatSession>('/user/sessions', { method: 'POST', body: {} })
  }

  getSession(sessionId: string): Promise<ChatSession> {
    return this.request<ChatSession>(`/user/sessions/${encodeURIComponent(sessionId)}`)
  }

  listMessages(sessionId: string): Promise<ChatMessage[]> {
    return this.request<ChatMessage[]>(`/user/sessions/${encodeURIComponent(sessionId)}/messages`)
  }

  sendMessage(sessionId: string, content: string): Promise<SendMessageResult> {
    return this.request<SendMessageResult>(`/user/sessions/${encodeURIComponent(sessionId)}/messages`, {
      method: 'POST',
      body: { content, metadata: { client: 'web' } },
    })
  }

  getAdminOverview(): Promise<AdminOverview> {
    return this.request<AdminOverview>('/admin/overview')
  }

  getAdminWorkers(): Promise<AdminWorker[]> {
    return this.request<AdminWorker[]>('/admin/workers')
  }

  getAdminProvider(): Promise<AdminProvider> {
    return this.request<AdminProvider>('/admin/provider')
  }

  getAdminKnowledge(): Promise<AdminKnowledge[]> {
    return this.request<AdminKnowledge[]>('/admin/knowledge')
  }

  getAdminMemory(): Promise<AdminMemory[]> {
    return this.request<AdminMemory[]>('/admin/memory')
  }

  getAdminPersona(): Promise<AdminPersona[]> {
    return this.request<AdminPersona[]>('/admin/persona')
  }

  getAdminSessions(): Promise<AdminSession[]> {
    return this.request<AdminSession[]>('/admin/sessions')
  }

  getAdminTraces(): Promise<AdminTrace[]> {
    return this.request<AdminTrace[]>('/admin/traces')
  }

  getDialogueLabCapabilities(): Promise<DialogueLabCapability[]> {
    return this.request<DialogueLabCapability[]>('/admin/dialogue-lab/capabilities')
  }

  getDialogueLabOverview(): Promise<DialogueLabOverview> {
    return this.request<DialogueLabOverview>('/admin/dialogue-lab/overview')
  }

  getQQLoginStatus(): Promise<QQLoginStatus> { return this.request('/admin/dialogue-lab/qq-login') }
  runQQLoginAction(action: QQLoginAction, value: { confirm_phrase: string; request_id: string; reason?: string }): Promise<QQLoginActionResult> {
    return this.request(`/admin/dialogue-lab/qq-login/${action}`, { method: 'POST', body: value })
  }
  async getQQLoginQr(): Promise<Blob> {
    const token = this.getAccessToken()
    if (!token) {
      this.onUnauthorized()
      throw new ApiError(401, '登录已失效')
    }
    let response: Response
    try {
      response = await fetch(apiUrl('/admin/dialogue-lab/qq-login/qr', this.apiBase), { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store' })
    } catch {
      throw new ApiError(0, '连接失败')
    }
    if (response.status === 401) this.onUnauthorized()
    if (!response.ok) throw new ApiError(response.status, await responseMessage(response))
    return response.blob()
  }

  getQQLoginWebUiToken(): Promise<{ token: string }> {
    return this.request('/admin/dialogue-lab/qq-login/webui-token')
  }

  listDebugSessions(): Promise<DebugSession[]> { return this.request('/admin/dialogue-lab/debug-sessions') }
  getDebugSession(debugId: string): Promise<DebugSessionDetail> { return this.request(`/admin/dialogue-lab/debug-sessions/${encodeURIComponent(debugId)}`) }
  createDebugSession(value: DebugSessionCreatePayload): Promise<DebugSession> { return this.request('/admin/dialogue-lab/debug-sessions', { method: 'POST', body: value }) }
  switchDebugSessionCard(debugId: string, value: DebugSessionSwitchCardPayload): Promise<DebugSession> { return this.request(`/admin/dialogue-lab/debug-sessions/${encodeURIComponent(debugId)}/switch-card`, { method: 'POST', body: value }) }
  clearDebugSession(debugId: string, value: DebugSessionClearPayload): Promise<void> { return this.request(`/admin/dialogue-lab/debug-sessions/${encodeURIComponent(debugId)}/clear`, { method: 'POST', body: value }) }
  sendDebugMessage(debugId: string, value: DebugSendPayload): Promise<DebugSendResult> { return this.request(`/admin/dialogue-lab/debug-sessions/${encodeURIComponent(debugId)}/messages`, { method: 'POST', body: value }) }

  runSearchQuery(value: SearchQueryPayload): Promise<SearchQueryResult> { return this.request('/admin/dialogue-lab/search/query', { method: 'POST', body: value }) }
  listSearchCache(): Promise<SearchCacheEntry[]> { return this.request('/admin/dialogue-lab/search/cache') }
  listSearchEvidence(): Promise<SearchEvidence[]> { return this.request('/admin/dialogue-lab/search/evidence') }
  getSearchEvidenceDetail(evidenceId: string): Promise<SearchEvidence> { return this.request(`/admin/dialogue-lab/search/evidence/${encodeURIComponent(evidenceId)}`) }
  listSearchSources(): Promise<SearchSource[]> { return this.request('/admin/dialogue-lab/search/sources') }
  listSearchCrawlTasks(): Promise<SearchCrawlTask[]> { return this.request('/admin/dialogue-lab/search/crawl-tasks') }
  runDueCrawlTasksDryRun(): Promise<SearchCrawlDryRun> { return this.request('/admin/dialogue-lab/search/crawl-tasks/run-due-dry-run', { method: 'POST' }) }

  listCards(filters: { search?: string; provider?: string; model?: string; status?: string } = {}): Promise<CharacterCard[]> {
    const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value).map(([key, value]) => [key, value!]))
    return this.request<CharacterCard[]>(`/admin/dialogue-lab/cards${query.size ? `?${query}` : ''}`)
  }
  getCard(cardId: string): Promise<CharacterCardDetail> { return this.request(`/admin/dialogue-lab/cards/${encodeURIComponent(cardId)}`) }
  createCard(card: CardWrite): Promise<CharacterCard> { return this.request('/admin/dialogue-lab/cards', { method: 'POST', body: card }) }
  updateCard(cardId: string, card: CardWrite): Promise<CharacterCard> { return this.request(`/admin/dialogue-lab/cards/${encodeURIComponent(cardId)}`, { method: 'PATCH', body: card }) }
  publishCard(cardId: string): Promise<CharacterCard> { return this.request(`/admin/dialogue-lab/cards/${encodeURIComponent(cardId)}/publish`, { method: 'POST', body: { confirm: true } }) }
  archiveCard(cardId: string): Promise<CharacterCard> { return this.request(`/admin/dialogue-lab/cards/${encodeURIComponent(cardId)}`, { method: 'DELETE', body: { confirm: true } }) }
  rollbackCard(cardId: string, revision_number: number): Promise<CharacterCard> { return this.request(`/admin/dialogue-lab/cards/${encodeURIComponent(cardId)}/rollback`, { method: 'POST', body: { confirm: true, revision_number } }) }
  importCCv3(card: Record<string, unknown>): Promise<CharacterCard> { return this.request('/admin/dialogue-lab/cards/import-ccv3', { method: 'POST', body: { card } }) }
  exportCCv3(cardId: string): Promise<Record<string, unknown>> { return this.request(`/admin/dialogue-lab/cards/${encodeURIComponent(cardId)}/export-ccv3`) }
  listCardBindings(): Promise<CardBinding[]> { return this.request('/admin/dialogue-lab/card-bindings') }
  setDebugDefault(card_id: string): Promise<CardBinding> { return this.request('/admin/dialogue-lab/card-bindings/debug-default', { method: 'POST', body: { card_id } }) }
  setBotDefault(card_id: string): Promise<CardBinding> { return this.request('/admin/dialogue-lab/card-bindings/bot-default', { method: 'POST', body: { card_id } }) }
  setQQDefault(card_id: string): Promise<CardBinding> { return this.request('/admin/dialogue-lab/card-bindings/qq-default', { method: 'POST', body: { card_id } }) }
  setGroupBinding(card_id: string, group_id: string): Promise<CardBinding> { return this.request('/admin/dialogue-lab/card-bindings/group', { method: 'POST', body: { card_id, group_id } }) }
  getSharedConfig(): Promise<Record<string, unknown>> { return this.request('/admin/dialogue-lab/shared-config') }
  updateSharedConfig(value: Record<string, unknown>): Promise<Record<string, unknown>> { return this.request('/admin/dialogue-lab/shared-config', { method: 'PATCH', body: value }) }
  listProviderProfiles(): Promise<ProviderProfile[]> { return this.request('/admin/dialogue-lab/provider-profiles') }
  createProviderProfile(value: { profile_id: string; name: string; description?: string }): Promise<ProviderProfile> { return this.request('/admin/dialogue-lab/provider-profiles', { method: 'POST', body: value }) }
  copyProviderProfile(id: string, value: { profile_id: string; name: string; description?: string }): Promise<ProviderProfile> { return this.request(`/admin/dialogue-lab/provider-profiles/${encodeURIComponent(id)}/copy`, { method: 'POST', body: value }) }
  updateProviderProfile(id: string, value: { name?: string; description?: string }): Promise<ProviderProfile> { return this.request(`/admin/dialogue-lab/provider-profiles/${encodeURIComponent(id)}`, { method: 'PATCH', body: value }) }
  activateProviderProfile(id: string): Promise<unknown> { return this.request(`/admin/dialogue-lab/provider-profiles/${encodeURIComponent(id)}/activate`, { method: 'POST', body: { confirm: true } }) }
  archiveProviderProfile(id: string): Promise<unknown> { return this.request(`/admin/dialogue-lab/provider-profiles/${encodeURIComponent(id)}/archive`, { method: 'POST', body: { confirm: true } }) }
  listProviderConfigs(id: string): Promise<Record<string, unknown>[]> { return this.request(`/admin/dialogue-lab/provider-profiles/${encodeURIComponent(id)}/providers`) }
  updateProviderConfig(id: string, provider: string, value: Record<string, unknown>): Promise<unknown> { return this.request(`/admin/dialogue-lab/provider-profiles/${encodeURIComponent(id)}/providers/${encodeURIComponent(provider)}`, { method: 'PATCH', body: value }) }
  resolveRuntimeConfig(cardId?: string, context: { scope?: string; sessionId?: string } = {}): Promise<Record<string, unknown>> { const query = new URLSearchParams(); if (cardId) query.set('card_id', cardId); if (context.scope) query.set('scope', context.scope); if (context.sessionId) query.set('session_id', context.sessionId); return this.request(`/admin/dialogue-lab/runtime-config/resolve${query.size ? `?${query}` : ''}`) }
  getModelRuntime(): Promise<Record<string, unknown>> { return this.request('/admin/dialogue-lab/model-runtime') }
  getMemoryWorkspace(filters: MemoryWorkspaceFilters = {}): Promise<MemoryWorkspace> { const query = new URLSearchParams(); for (const [key, value] of Object.entries(filters)) if (value !== undefined && value !== '') query.set(key, String(value)); return this.request(`/admin/dialogue-lab/memory-workspace${query.size ? `?${query}` : ''}`) }
  getMemoryEditSchema(viewType: MemoryEditView, recordId: string): Promise<MemoryEditSchema> { return this.request(`/admin/dialogue-lab/memory-workspace/${encodeURIComponent(viewType)}/${encodeURIComponent(recordId)}/edit-schema`) }
  patchMemoryRecord(viewType: 'atom', recordId: string, value: { expected_record_hash: string; confirm: string; reason?: string; payload: MemoryAtomEditPayload }): Promise<MemoryEditResult> { return this.request(`/admin/dialogue-lab/memory-workspace/${encodeURIComponent(viewType)}/${encodeURIComponent(recordId)}`, { method: 'PATCH', body: value }) }
  getMemoryDeleteSchema(viewType: MemoryEditView, recordId: string): Promise<MemoryDeleteSchema> { return this.request(`/admin/dialogue-lab/memory-workspace/${encodeURIComponent(viewType)}/${encodeURIComponent(recordId)}/delete-schema`) }
  deleteMemoryRecord(viewType: 'atom', recordId: string, value: { expected_record_hash: string; confirm: string; reason?: string }): Promise<MemoryDeleteResult> { return this.request(`/admin/dialogue-lab/memory-workspace/${encodeURIComponent(viewType)}/${encodeURIComponent(recordId)}`, { method: 'DELETE', body: value }) }
  getMemoryClearPreview(value: MemoryClearPreviewRequest): Promise<MemoryClearPreview> { return this.request('/admin/dialogue-lab/memory-workspace/clear-preview', { method: 'POST', body: value }) }
  listMemoryRecordRevisions(viewType: MemoryEditView, recordId: string): Promise<MemoryRevision[]> { return this.request(`/admin/dialogue-lab/memory-workspace/${encodeURIComponent(viewType)}/${encodeURIComponent(recordId)}/revisions`) }
  listMemoryAuditEvents(filters: { view_type?: string; record_id?: string; action?: string; result?: string; limit?: number } = {}): Promise<MemoryAuditEvent[]> { const query = new URLSearchParams(); for (const [key, value] of Object.entries(filters)) if (value !== undefined && value !== '') query.set(key, String(value)); return this.request(`/admin/dialogue-lab/memory-workspace/audit${query.size ? `?${query}` : ''}`) }

  private async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const { authenticated = true, body, ...requestOptions } = options
    const headers = new Headers(requestOptions.headers)
    if (body !== undefined) {
      headers.set('Content-Type', 'application/json')
    }
    if (authenticated) {
      const token = this.getAccessToken()
      if (!token) {
        this.onUnauthorized()
        throw new ApiError(401, '登录已失效')
      }
      headers.set('Authorization', `Bearer ${token}`)
    }

    let response: Response
    try {
      response = await fetch(apiUrl(path, this.apiBase), {
        ...requestOptions,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      })
    } catch {
      throw new ApiError(0, '连接失败')
    }

    if (response.status === 401 && authenticated) {
      this.onUnauthorized()
    }
    if (!response.ok) {
      throw new ApiError(response.status, await responseMessage(response))
    }
    if (response.status === 204) {
      return undefined as T
    }
    return (await response.json()) as T
  }
}

async function responseMessage(response: Response): Promise<string> {
  try {
    const payload: unknown = await response.json()
    if (typeof payload === 'object' && payload !== null && 'detail' in payload && typeof payload.detail === 'string') {
      return payload.detail
    }
  } catch {
    // The API may return an empty error response.
  }
  return response.status >= 500 ? '服务器错误' : '请求未完成'
}