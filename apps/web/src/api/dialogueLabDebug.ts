export type DebugSession = {
  id: string
  session_id: string
  scope: string
  card_id: string | null
  created_at: string
  updated_at: string
}

export type DebugAudit = {
  action: string
  result: string
  session_id: string | null
  scope: string | null
  card_id: string | null
  metadata: Record<string, unknown>
  created_at: string
}

export type DebugMessageSummary = {
  role: string
  content_hash: string
  content_length: number
}

export type DebugSessionDetail = DebugSession & {
  message_count: number
  message_summary: DebugMessageSummary[]
  audits: DebugAudit[]
}

export type DebugSendResult = {
  session_id: string
  trace_id: string
  provider: string
  model_id: string | null
  runtime_mode: string
  assistant_message: string
  timing: Record<string, number | null>
  debug_payload_available: boolean
  debug_payload: {
    context?: Record<string, unknown>
    model_messages?: {
      message_count?: number
      roles?: string[]
      content_hashes?: string[]
      content_lengths?: number[]
    }
  } | null
}

export type DebugSessionCreatePayload = { scope?: string; card_id?: string | null }
export type DebugSessionSwitchCardPayload = { card_id: string | null }
export type DebugSessionClearPayload = { confirm: 'CLEAR_DEBUG_SESSION' }
export type DebugSendPayload = { content: string; provider_override?: string; model_override?: string; raw_debug: boolean }