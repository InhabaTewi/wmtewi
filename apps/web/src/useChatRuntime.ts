import { useEffect, useRef, useState } from 'react'
import { ApiError, type ApiClient, type ChatModelOptions, type ModelRuntime } from './api'

type Speech = { messageId: string; audio?: Blob[]; error?: string }

function base64ToBlob(base64: string, mime = 'audio/wav'): Blob {
  const binary = atob(base64)
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
  return new Blob([bytes], { type: mime })
}

function useMessageSpeech(api: ApiClient, sessionId: string | null) {
  const [speech, setSpeech] = useState<Speech | null>(null)
  const request = useRef<AbortController | null>(null)

  useEffect(() => () => {
    request.current?.abort()
    setSpeech(null)
  }, [api, sessionId])

  const speak = async (messageId: string) => {
    if (!sessionId) return
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setSpeech({ messageId })
    try {
      const result = await api.messageSpeech(sessionId, messageId, controller.signal)
      if (controller.signal.aborted) return
      const audio = result.segments.map((segment) => base64ToBlob(segment.audio_base64))
      setSpeech({ messageId, audio })
    } catch (error) {
      if (!controller.signal.aborted) {
        setSpeech({ messageId, error: error instanceof ApiError ? error.message : '请稍后重试' })
      }
    }
  }

  return { speech, speak, generating: !!speech && !speech.audio && !speech.error }
}

export function useChatRuntime(api: ApiClient, active: boolean, sessionId: string | null, sending: boolean) {
  const [runtime, setRuntime] = useState<ModelRuntime | null>(null)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [choices, setChoices] = useState<Record<string, ChatModelOptions>>({})
  const voice = useMessageSpeech(api, active && runtime?.enabled ? sessionId : null)
  const polling = !!runtime?.enabled && (sending || voice.generating)

  useEffect(() => () => setChoices({}), [api])
  useEffect(() => () => setRuntime(null), [api, active])

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    let timer: number | undefined
    const refresh = async () => {
      try {
        const next = await api.getUserModelRuntime(controller.signal)
        if (controller.signal.aborted) return
        setRuntime(next.enabled ? next : null)
        setError('')
        if (!next.enabled) setChoices({})
        else if (!next.external_analysis_allowed || !next.modes.includes('HYBRID_AGENT')) {
          setChoices((current) => Object.fromEntries(Object.entries(current).map(([id, choice]) =>
            [id, { ...choice, allow_external_analysis: false }],
          )))
        }
      } catch (cause) {
        if (controller.signal.aborted) return
        setError(cause instanceof ApiError ? cause.message : '请稍后重试')
      }
      if (polling) timer = window.setTimeout(refresh, 1500)
    }
    void refresh()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [api, active, polling, revision])

  if (!active || !runtime?.enabled || !sessionId) return null
  const choice = choices[sessionId]
  const mode = runtime.modes.find((item) => item === choice?.model_mode)
    ?? runtime.modes.find((item) => item === runtime.default_mode) ?? runtime.modes[0]
  const options: ChatModelOptions = {
    model_mode: mode,
    allow_external_analysis: mode === 'HYBRID_AGENT' && runtime.external_analysis_allowed && choice?.allow_external_analysis === true,
  }
  const select = (next: ChatModelOptions) => setChoices((current) => ({ ...current, [sessionId]: next }))
  return { runtime, options, select, error, refresh: () => setRevision((value) => value + 1), ...voice }
}

export type ChatRuntime = NonNullable<ReturnType<typeof useChatRuntime>>
