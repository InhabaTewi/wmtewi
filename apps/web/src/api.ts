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

export type PersonalMemoryPolicy = 'off' | 'review' | 'high_confidence' | 'explicit'
export type PersonalMemoryType = 'stable_fact' | 'preference' | 'relationship' | 'state_change' | 'event' | 'task'
export type PersonalMemory = {
  id: string; type: string; content: string; confirmed: boolean; valid_to: string | null;
  version: number; session_id: string | null; source_message_id: string | null; supersedes_id: string | null;
}
export type PersonalCollection = { id: string; name: string }
export type PersonalDocument = { id: string; source_uri: string; version: number }
export type PersonalWork = {
  id: string; kind: string; state: string; attempts: number; error: string | null; result_id: string | null
}
export type PersonalHit = {
  id: string; source_uri: string | null; document_version: number | null; ordinal: number | null; content: string;
}

export type ChatMessage = {
  id: string
  role: 'user' | 'assistant' | string
  content: string
  trace_id: string | null
  created_at: string
  knowledge_sources?: { id: string; source_uri: string | null; document_version: number | null; ordinal: number | null }[]
  inference?: Record<string, string | number | boolean | null> | null
}

export type ModelMode = 'LOCAL_ONLY' | 'EXTERNAL_ONLY' | 'HYBRID_AGENT'

export type ModelRuntime = {
  enabled: boolean
  managed_models?: boolean
  modes: ModelMode[]
  default_mode: string
  models: { model_type: string; state: string; active_requests: number; available: boolean; loaded_model?: string | null; voice_name?: string }[]
  queue_depth: number
  external_analysis_allowed: boolean
  worker?: {
    worker_id: string
    effective_status: string
    enabled: boolean
    loaded_model: string | null
    service_version: string | null
  }
  gpu?: {
    name?: string | null
    total_mib?: number | null
    used_mib: number | null
    free_mib: number | null
  }
}

export type ChatModelOptions = {
  model_mode: ModelMode
  allow_external_analysis: boolean
  routing?: RoutingOptions
  consent_once?: DataScope[]
  consent_revision?: string
}

export type ExternalMode = Exclude<ModelMode, 'LOCAL_ONLY'>
export type DataScope = 'question' | 'history' | 'memory' | 'knowledge' | 'file' | 'profile' | 'persona'
export type RoutingOptions = { mode: ModelMode; model: string | null; assist: 'off' | 'auto' | 'manual'; wait_seconds: number }
export type Consent = { model: string; mode: ExternalMode; scopes: DataScope[]; target_revision?: string }
export type ModelCatalogItem = {
  id: string; alias: string; provider: string; modes: ExternalMode[]; scopes: DataScope[]
  default_for: ExternalMode[]; remaining_calls: number; available: boolean; health: string; target_revision: string
  price: { currency: string; version: string; input_micros_per_million: number; output_micros_per_million: number } | null
}
export type ExternalUsage = {
  trace_id: string; provider: string; model: string; status: string; metering: string
  total_tokens: number | null; cost_micros: number | null; reserved_micros: number | null; currency: string | null
}
export type AdminExternalUsage = ExternalUsage & { error: string | null }
export type ManagedProviderConfig = {
  name: string; protocol: string; endpoint: string; secret_ref: string; enabled: boolean; internal: boolean
  connect_timeout: number; read_timeout: number; health_retries: number; max_concurrent: number
}
export type ManagedModelConfig = {
  provider: string; remote_model: string; alias: string; enabled: boolean; modes: string[]
  default_for: string[]; allowed_user_ids?: string[] | null; allowed_scopes: string[]; max_input_tokens: number; max_output_tokens: number
  daily_calls: number; user_daily_calls: number; daily_cost_micros: number | null
  user_daily_cost_micros: number | null; request_cost_micros: number | null
  price: { currency: string; version: string; input_micros_per_million: number; output_micros_per_million: number } | null
}
export type ModelAdministration = {
  providers: { id: string; config: ManagedProviderConfig; key_configured: boolean; last_success_at: string | null; last_error: string | null }[]
  models: { id: string; config: ManagedModelConfig }[]
  budgets: {
    user_daily_cost_micros: Record<string, number>
    provider_daily_cost_micros: Record<string, number>
    system_daily_cost_micros: Record<string, number>
  }
  usage: AdminExternalUsage[]
}

export type SendMessageResult = {
  session_id: string
  user_message: ChatMessage
  assistant_message: ChatMessage
  trace_id: string
  provider: string
  runtime_mode: 'local' | 'api'
}

export type SpeechSegments = {
  segments: { index: number; audio_base64: string }[]
  count: number
}

export type R12ReviewMode = {
  scope_type: 'global' | 'group' | 'private'
  scope_id: string | null
  mode: 'off' | 'review' | 'training_only'
  passive_enabled: boolean
  proactive_enabled: boolean
}

export type R12ReviewCandidate = {
  id: string
  generation: number
  source_order: number
  display_order: number
  content: string
  model_version: string | null
  preference_score?: number | null
  ranking_reasons?: string[]
  ranker_version?: string | null
  is_valid: boolean
  invalid_reason: string | null
}

export type R12ReviewEvent = {
  id: string
  connection_identity: string
  event_type: string
  message_type: 'private' | 'group'
  session_id: string
  target_id: string
  message_id: string
  input_text: string
  status: string
  is_proactive: boolean
  proactive_intent: string | null
  persona_id: string | null
  persona_version: string | null
  model_version: string | null
  generation_parameters: Record<string, unknown>
  created_at: string
  candidates: R12ReviewCandidate[]
  decision: {
    id: string
    decision_kind: 'candidate' | 'free_text' | 'edited' | 'not_send' | 'training_only' | 'silence'
    candidate_id: string | null
    final_text: string | null
    send_requested: boolean
    created_at: string
  } | null
  outbox: {
    id: string
    target_type: string
    target_id: string
    message_class: string
    status: string
    attempt_count: number
    error_code: string | null
    external_message_id: string | null
    created_at: string
  } | null
  context_snapshot: Record<string, unknown> | null
}

export type R12ReviewDecisionPayload = {
  decision_kind: 'candidate' | 'free_text' | 'edited' | 'not_send' | 'training_only' | 'silence'
  candidate_order?: number
  final_text?: string
  send: boolean
}

export type R12ProactiveReviewPayload = {
  connection_identity: string
  target_type: 'private' | 'group'
  target_id: string
  idempotency_key: string
  intent: string
}

export type R12PreferenceSignal = {
  key: string
  value: string
  topic_type: string
  confidence: number
  evidence_type: string
  reason: string
}

export type R12PreferenceProfile = {
  scope_type: 'session' | 'user' | 'group_user' | 'global'
  scope_key: string
  version: number
  state: Record<string, unknown>
  history: { version: number; status: string; restored_from_version: number | null; created_at: string }[]
  expires_at: string | null
  created_at: string
}

export type R12PreferenceFeedback = {
  review_feedback_id: string
  review_event_id: string
  decision_kind: R12ReviewDecisionPayload['decision_kind']
  topic_type: string
  analysis: { signals?: R12PreferenceSignal[]; [key: string]: unknown }
  created_at: string
}

export type R12PreferenceConfig = {
  ranking_enabled: boolean
  prompt_adaptation_enabled: boolean
  ranker_version: string
}

export type R12TrainingSample = {
  id: string
  review_feedback_id: string
  sample_type: 'sft' | 'dpo' | 'proactive' | 'ranking'
  status: 'pending_review' | 'approved' | 'rejected' | 'frozen'
  preview: string | null
  quality_flags: string[]
  created_at: string
  reviewed_at: string | null
  frozen_dataset_id: string | null
}

export type R12TrainingDataset = {
  id: string
  dataset_kind: R12TrainingSample['sample_type']
  version: string
  status: 'frozen' | 'exported'
  sample_count: number
  sha256: string
  local_model_dataset_id: string | null
  created_at: string
  jsonl_content?: string
}

export type R12PreferenceEvaluation = {
  id: string
  dataset_version: string
  seed: number
  metrics: Record<string, unknown>
  cases: Record<string, unknown>[]
  created_at: string
}

export type R12ReviewReviewer = {
  connection_identity: string
  qq_user_id: string
  is_active: boolean
  created_at: string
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
  enabled: boolean
  capabilities: string[]
  capability_statuses?: Record<string, string>
  gpu_name: string | null
  gpu_count: number | null
  vram_total_mb: number | null
  vram_used_mb: number | null
  vram_free_mb?: number | null
  gpu_utilization_percent: number | null
  gpu_temperature_c?: number | null
  loaded_model: string | null
  current_task_id: string | null
  service_version: string | null
  last_error_category: string | null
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

export type QQRuntimePolicy = {
  chat_mode: ModelMode
  effective_chat_mode: ModelMode
  group_chat_enabled: boolean
  effective_group_chat_enabled: boolean
  external_analysis_enabled: boolean
  effective_external_analysis_enabled: boolean
  outbound_enabled: boolean
  effective_outbound_enabled: boolean
  emergency_stop: boolean
  daily_reply_limit: number
  per_minute_reply_limit: number
  batch_window_ms: number
  batch_max_wait_ms: number
  batch_max_items: number
  inference_enabled: boolean
  updated_at: string
}

export type QQReplyMode = 'off' | 'mention' | 'mention_or_keyword' | 'all'

export type QQGroupPolicy = {
  group_id: string
  group_id_masked: string
  allowlisted_by_deployment: boolean
  configured: boolean
  enabled: boolean
  reply_mode: QQReplyMode
  nickname_keywords: string[]
  cooldown_seconds: number
  per_minute_limit: number
  user_allowlist_masked: string[]
  user_blocklist_masked: string[]
  admin_bypass_cooldown: boolean
  updated_at: string | null
}

export type QQGroupPolicyWrite = {
  enabled: boolean
  reply_mode: QQReplyMode
  nickname_keywords: string[]
  cooldown_seconds: number
  per_minute_limit: number
  user_allowlist: string[]
  user_blocklist: string[]
  admin_bypass_cooldown: boolean
}

export type QQEventTrace = {
  trace_id: string
  created_at: string
  post_type: string
  message_type: string | null
  notice_type: string | null
  group_id_masked: string | null
  user_id_masked: string | null
  message_id: string | null
  decision: string
  reason: string
  content_preview: string | null
  channel_event_id: string | null
}

export type QQTransportStatus = {
  inbound_enabled: boolean
  outbound_sink: 'disabled' | 'contract_capture' | 'onebot_unverified' | 'unreachable'
  real_qq_login: false
  napcat_state: 'not_deployed' | 'broker_unhealthy' | 'broker_healthy'
  inference_enabled: boolean
  emergency_stop: boolean
  buffered_messages: number
  recoverable_messages: number
}

export type QQBufferRecovery = {
  recovered_batches: number
  recovered_messages: number
  discarded_messages: number
}

export type QQChannelEvent = {
  event_id: string
  bot_id: string | null
  message_type: string | null
  group_id_masked: string | null
  user_id_masked: string
  status: string
  outbound_status: string | null
  failure_category: string | null
  trigger_reason?: string | null
  model_provider?: string | null
  reply_preview?: string | null
  created_at: string
}

export type QQBindingChallengeCreated = {
  challenge_id: string
  one_time_code: string
  expires_at: string
}

export type QQBindingChallengeStatus = {
  challenge_id: string
  state: 'waiting_for_qq' | 'waiting_for_web_confirmation' | 'expired' | 'completed'
  qq_subject_masked: string | null
  expires_at: string
}

export type QQBindingStatus = {
  is_bound: boolean
  qq_subject_masked: string | null
  bound_at: string | null
}

export type QQSimulation = {
  action: 'reply' | 'ignored' | 'unsupported'
  trigger_model: false
  allow_reply: boolean
  memory_scope: 'none' | 'qq-private-session' | 'qq-group'
  outbound_target_masked: string | null
  reason: string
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
  rawBody?: Blob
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

  personalMemories(query: string, history: boolean): Promise<PersonalMemory[]> {
    return this.request(`/user/memory?${new URLSearchParams({ query, history: String(history) })}`)
  }
  createPersonalMemory(type: PersonalMemoryType, content: string): Promise<PersonalMemory> {
    return this.request('/user/memory', { method: 'POST', body: { type, content } })
  }
  memoryPolicy(): Promise<{ policy: PersonalMemoryPolicy }> { return this.request('/user/memory/policy') }
  saveMemoryPolicy(policy: PersonalMemoryPolicy): Promise<{ policy: PersonalMemoryPolicy }> {
    return this.request('/user/memory/policy', { method: 'PUT', body: { policy } })
  }
  confirmMemory(id: string): Promise<PersonalMemory> {
    return this.request(`/user/memory/${encodeURIComponent(id)}/confirm`, { method: 'POST' })
  }
  correctMemory(id: string, content: string): Promise<PersonalMemory> {
    return this.request(`/user/memory/${encodeURIComponent(id)}`, { method: 'PATCH', body: { content } })
  }
  forgetMemory(id: string): Promise<void> {
    return this.request(`/user/memory/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }
  personalCollections(): Promise<PersonalCollection[]> { return this.request('/user/knowledge/collections') }
  createPersonalCollection(name: string): Promise<PersonalCollection> {
    return this.request('/user/knowledge/collections', { method: 'POST', body: { name } })
  }
  personalDocuments(collection: string): Promise<PersonalDocument[]> {
    return this.request(`/user/knowledge/collections/${encodeURIComponent(collection)}/documents`)
  }
  uploadPersonalDocument(collection: string, file: File, background = false): Promise<PersonalDocument | PersonalWork> {
    return this.request(`/user/knowledge/collections/${encodeURIComponent(collection)}/files?filename=${encodeURIComponent(file.name)}&background=${background}`, {
      method: 'POST', rawBody: file,
    })
  }
  reindexPersonalDocument(collection: string, id: string, background = false): Promise<PersonalDocument | PersonalWork> {
    return this.request(`/user/knowledge/collections/${encodeURIComponent(collection)}/documents/${encodeURIComponent(id)}/reindex?background=${background}`, { method: 'POST' })
  }
  personalWork(): Promise<PersonalWork[]> {
    return this.request('/user/work')
  }
  knowledgeSource(id: string): Promise<PersonalHit> {
    return this.request(`/user/knowledge/sources/${encodeURIComponent(id)}`)
  }
  updatePersonalWork(id: string, action: 'retry' | 'cancel'): Promise<PersonalWork> {
    return this.request(`/user/work/${encodeURIComponent(id)}/${action}`, { method: 'POST' })
  }
  deletePersonalDocument(collection: string, id: string): Promise<void> {
    return this.request(`/user/knowledge/collections/${encodeURIComponent(collection)}/documents/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }
  searchPersonalDocuments(collection: string, query: string): Promise<PersonalHit[]> {
    return this.request(`/user/knowledge/collections/${encodeURIComponent(collection)}/search`, { method: 'POST', body: { query } })
  }

  logout(): Promise<void> {
    return this.request<void>('/auth/logout', { method: 'POST' })
  }

  changeOwnPassword(currentPassword: string, newPassword: string): Promise<void> {
    return this.request('/me/password', { method: 'POST', body: { current_password: currentPassword, new_password: newPassword } })
  }

  modelCatalog(signal?: AbortSignal): Promise<{ enabled: boolean; models: ModelCatalogItem[] }> {
    return this.request('/user/model-routing', { signal })
  }
  modelPreferences(sid: string, signal?: AbortSignal): Promise<RoutingOptions> {
    return this.request(`/user/model-routing/sessions/${encodeURIComponent(sid)}`, { signal })
  }
  saveModelPreferences(sid: string, options: RoutingOptions): Promise<RoutingOptions> {
    return this.request(`/user/model-routing/sessions/${encodeURIComponent(sid)}`, { method: 'PUT', body: options })
  }
  previewModelConsent(consent: Consent, sid: string, signal?: AbortSignal): Promise<{ scopes: DataScope[] }> {
    return this.request(`/user/model-routing/consent/preview?${new URLSearchParams({ sid })}`, {
      method: 'POST', body: consent, signal,
    })
  }
  saveModelConsent(consent: Consent, sid?: string): Promise<{ scopes: DataScope[] }> {
    const query = sid ? `?${new URLSearchParams({ sid })}` : ''
    return this.request(`/user/model-routing/consent${query}`, { method: 'PUT', body: consent })
  }
  externalUsage(): Promise<ExternalUsage[]> { return this.request('/user/model-routing/usage') }
  modelAdministration(): Promise<ModelAdministration> { return this.request('/admin/model-routing') }
  saveManagedModel(kind: 'models' | 'providers', id: string, config: Record<string, unknown>): Promise<{ id: string }> {
    return this.request(`/admin/model-routing/${kind}/${encodeURIComponent(id)}`, { method: 'PUT', body: config })
  }
  testManagedModel(id: string): Promise<{ state: string; detail?: string }> {
    return this.request(`/admin/model-routing/models/${encodeURIComponent(id)}/test`, { method: 'POST' })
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

  getUserModelRuntime(signal?: AbortSignal): Promise<ModelRuntime> {
    return this.request('/user/model-runtime', { cache: 'no-store', signal })
  }

  sendMessage(
    sessionId: string, content: string, options?: ChatModelOptions, signal?: AbortSignal, generationId?: string,
    requireKnowledgeSources = false, knowledgeDocumentId?: string,
  ): Promise<SendMessageResult> {
    return this.request<SendMessageResult>(`/user/sessions/${encodeURIComponent(sessionId)}/messages`, {
      method: 'POST',
      body: {
        content, metadata: { client: 'web' }, generation_id: generationId,
        require_knowledge_sources: requireKnowledgeSources || undefined, ...options,
        knowledge_document_id: knowledgeDocumentId,
      },
      signal,
    })
  }

  cancelGeneration(sessionId: string, generationId: string): Promise<{ session_id: string; generation_id: string | null; cancelled: boolean }> {
    return this.request(`/user/sessions/${encodeURIComponent(sessionId)}/messages/cancel`, {
      method: 'POST',
      body: { generation_id: generationId },
    })
  }

  async messageSpeech(sessionId: string, messageId: string, signal?: AbortSignal): Promise<SpeechSegments> {
    const path = `/user/sessions/${encodeURIComponent(sessionId)}/messages/${encodeURIComponent(messageId)}/speech`
    return this.request<SpeechSegments>(path, { method: 'POST', signal })
  }

  getAdminOverview(): Promise<AdminOverview> {
    return this.request<AdminOverview>('/admin/overview')
  }

  listR12ReviewEvents(status = ''): Promise<R12ReviewEvent[]> {
    const query = status ? `?${new URLSearchParams({ status })}` : ''
    return this.request(`/admin/r12/reviews${query}`)
  }

  getR12ReviewEvent(eventId: string): Promise<R12ReviewEvent> {
    return this.request(`/admin/r12/reviews/${encodeURIComponent(eventId)}`)
  }

  regenerateR12ReviewCandidates(eventId: string): Promise<R12ReviewEvent> {
    return this.request(`/admin/r12/reviews/${encodeURIComponent(eventId)}/regenerate`, { method: 'POST' })
  }

  decideR12ReviewEvent(eventId: string, value: R12ReviewDecisionPayload): Promise<R12ReviewEvent['decision']> {
    return this.request(`/admin/r12/reviews/${encodeURIComponent(eventId)}/decision`, { method: 'POST', body: value })
  }

  retryR12ReviewOutbox(outboxId: string): Promise<R12ReviewEvent['outbox']> {
    return this.request(`/admin/r12/reviews/outbox/${encodeURIComponent(outboxId)}/retry`, { method: 'POST' })
  }

  createR12ProactiveReview(value: R12ProactiveReviewPayload): Promise<R12ReviewEvent> {
    return this.request('/admin/r12/reviews/proactive', { method: 'POST', body: value })
  }

  listR12ReviewModes(): Promise<R12ReviewMode[]> {
    return this.request('/admin/r12/reviews/modes')
  }

  setR12ReviewMode(value: R12ReviewMode): Promise<R12ReviewMode> {
    return this.request('/admin/r12/reviews/modes', { method: 'PUT', body: value })
  }

  listR12Reviewers(): Promise<R12ReviewReviewer[]> {
    return this.request('/admin/r12/reviewers')
  }

  setR12Reviewer(value: Pick<R12ReviewReviewer, 'connection_identity' | 'qq_user_id' | 'is_active'>): Promise<R12ReviewReviewer> {
    return this.request('/admin/r12/reviewers', { method: 'POST', body: value })
  }

  deactivateR12Reviewer(connectionIdentity: string, qqUserId: string): Promise<void> {
    return this.request(`/admin/r12/reviewers/${encodeURIComponent(connectionIdentity)}/${encodeURIComponent(qqUserId)}`, { method: 'DELETE' })
  }

  listR12PreferenceProfiles(): Promise<R12PreferenceProfile[]> {
    return this.request('/admin/r12/preferences/profiles')
  }

  listR12PreferenceFeedback(): Promise<R12PreferenceFeedback[]> {
    return this.request('/admin/r12/preferences/feedback')
  }

  rollbackR12Preference(scopeType: string, scopeKey: string, targetVersion: number): Promise<R12PreferenceProfile> {
    return this.request(
      `/admin/r12/preferences/${encodeURIComponent(scopeType)}/${encodeURIComponent(scopeKey)}/rollback`,
      { method: 'POST', body: { target_version: targetVersion } },
    )
  }

  revokeR12Preference(scopeType: string, scopeKey: string): Promise<R12PreferenceProfile> {
    return this.request(
      `/admin/r12/preferences/${encodeURIComponent(scopeType)}/${encodeURIComponent(scopeKey)}/revoke`,
      { method: 'POST' },
    )
  }

  approveR12GlobalPreference(feedbackId: string, signalKey: string, signalValue: string): Promise<R12PreferenceProfile> {
    return this.request(`/admin/r12/preferences/feedback/${encodeURIComponent(feedbackId)}/approve-global`, {
      method: 'POST',
      body: { signal_key: signalKey, signal_value: signalValue },
    })
  }

  getR12PreferenceConfig(): Promise<R12PreferenceConfig> {
    return this.request('/admin/r12/preferences/config')
  }

  setR12PreferenceConfig(value: Pick<R12PreferenceConfig, 'ranking_enabled' | 'prompt_adaptation_enabled'>): Promise<R12PreferenceConfig> {
    return this.request('/admin/r12/preferences/config', { method: 'PUT', body: value })
  }

  listR12TrainingSamples(status = '', sampleType = ''): Promise<R12TrainingSample[]> {
    const params = new URLSearchParams()
    if (status) params.set('status', status)
    if (sampleType) params.set('sample_type', sampleType)
    const query = params.size > 0 ? `?${params}` : ''
    return this.request(`/admin/r12/training/samples${query}`)
  }

  decideR12TrainingSample(sampleId: string, approved: boolean): Promise<R12TrainingSample> {
    return this.request(`/admin/r12/training/samples/${encodeURIComponent(sampleId)}/decision`, {
      method: 'POST',
      body: { approved },
    })
  }

  listR12TrainingDatasets(): Promise<R12TrainingDataset[]> {
    return this.request('/admin/r12/training/datasets')
  }

  freezeR12TrainingDataset(datasetKind: R12TrainingSample['sample_type'], version: string): Promise<R12TrainingDataset> {
    return this.request('/admin/r12/training/datasets/freeze', {
      method: 'POST',
      body: { dataset_kind: datasetKind, version },
    })
  }

  exportR12TrainingDataset(datasetId: string): Promise<R12TrainingDataset> {
    return this.request(`/admin/r12/training/datasets/${encodeURIComponent(datasetId)}/export`)
  }

  runR12PreferenceEvaluation(seed = 12): Promise<R12PreferenceEvaluation> {
    return this.request('/admin/r12/preferences/evaluations', { method: 'POST', body: { seed } })
  }

  listR12PreferenceEvaluations(): Promise<R12PreferenceEvaluation[]> {
    return this.request('/admin/r12/preferences/evaluations')
  }

  getR12PreferenceMetrics(): Promise<Record<string, unknown>> {
    return this.request('/admin/r12/preferences/metrics')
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
  getQQRuntimePolicy(): Promise<QQRuntimePolicy> {
    return this.request('/admin/dialogue-lab/qq-channel/policy')
  }
  updateQQRuntimePolicy(value: Partial<Omit<QQRuntimePolicy, 'effective_chat_mode' | 'effective_group_chat_enabled' | 'effective_external_analysis_enabled' | 'effective_outbound_enabled' | 'inference_enabled' | 'updated_at'>> & { confirm_phrase: string; request_id: string }): Promise<QQRuntimePolicy> {
    return this.request('/admin/dialogue-lab/qq-channel/policy', { method: 'PATCH', body: value })
  }
  listQQGroupPolicies(): Promise<QQGroupPolicy[]> {
    return this.request('/admin/dialogue-lab/qq-channel/groups')
  }
  putQQGroupPolicy(groupId: string, value: QQGroupPolicyWrite & { confirm_phrase: string; request_id: string }): Promise<QQGroupPolicy> {
    return this.request(`/admin/dialogue-lab/qq-channel/groups/${encodeURIComponent(groupId)}`, { method: 'PUT', body: value })
  }
  listQQEventTraces(limit = 100, decision?: string): Promise<QQEventTrace[]> {
    const query = new URLSearchParams({ limit: String(limit) })
    if (decision) query.set('decision', decision)
    return this.request(`/admin/dialogue-lab/qq-channel/traces?${query}`)
  }
  getQQTransportStatus(): Promise<QQTransportStatus> {
    return this.request('/admin/dialogue-lab/qq-channel/transport')
  }
  recoverQQBuffered(): Promise<QQBufferRecovery> {
    return this.request('/admin/dialogue-lab/qq-channel/recover-buffered', { method: 'POST' })
  }
  listQQChannelEvents(limit = 100): Promise<QQChannelEvent[]> {
    return this.request(`/admin/dialogue-lab/qq-channel/events?limit=${limit}`)
  }
  simulateQQEvent(event: Record<string, unknown>): Promise<QQSimulation> {
    return this.request('/admin/dialogue-lab/qq-channel/simulate', { method: 'POST', body: { event } })
  }
  createQQBindingChallenge(): Promise<QQBindingChallengeCreated> {
    return this.request('/admin/dialogue-lab/qq-channel/bindings/challenges', { method: 'POST' })
  }
  getQQBindingChallenge(id: string): Promise<QQBindingChallengeStatus> {
    return this.request(`/admin/dialogue-lab/qq-channel/bindings/challenges/${encodeURIComponent(id)}`)
  }
  getQQBinding(): Promise<QQBindingStatus> {
    return this.request('/admin/dialogue-lab/qq-channel/bindings/current')
  }
  confirmQQBinding(id: string, value: { confirm_phrase: string; request_id: string }): Promise<QQBindingStatus> {
    return this.request(`/admin/dialogue-lab/qq-channel/bindings/challenges/${encodeURIComponent(id)}/confirm`, { method: 'POST', body: value })
  }
  revokeQQBinding(value: { confirm_phrase: string; request_id: string }): Promise<QQBindingStatus> {
    return this.request('/admin/dialogue-lab/qq-channel/bindings/current', { method: 'DELETE', body: value })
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
    const response = await this.requestResponse(path, options)
    if (response.status === 204) {
      return undefined as T
    }
    return (await response.json()) as T
  }

  private async requestResponse(path: string, options: RequestOptions): Promise<Response> {
    const { authenticated = true, body, rawBody, ...requestOptions } = options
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
        body: rawBody ?? (body === undefined ? undefined : JSON.stringify(body)),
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
    return response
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