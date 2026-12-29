import { useEffect, useRef, useState } from 'react'
import type { ModelMode, ModelRuntime } from './api'
import type { ChatRuntime } from './useChatRuntime'

const modeLabels: Record<ModelMode, string> = {
  LOCAL_ONLY: '仅本地',
  EXTERNAL_ONLY: '仅外部',
  HYBRID_AGENT: '混合代理',
}

function describeModel(model: ModelRuntime['models'][number]) {
  const state = model.state === 'LOADING' ? '加载中' : model.active_requests > 0 ? `推理中 × ${model.active_requests}`
    : model.state === 'READY' ? '就绪' : ''
  return [model.model_type, model.state, state, !model.available && '不可用'].filter(Boolean).join(' ')
}

export function ChatRuntimeControls({ chat, sending }: { chat: ChatRuntime; sending: boolean }) {
  const { runtime, options, select } = chat
  return (
    <div className="chat-runtime">
      <label>模型模式
        <select value={options.model_mode} disabled={sending} onChange={(event) => select({
          model_mode: event.target.value as ModelMode, allow_external_analysis: false,
        })}>
          {runtime.modes.map((mode) => <option key={mode} value={mode}>{modeLabels[mode]}</option>)}
        </select>
      </label>
      {options.model_mode === 'HYBRID_AGENT' && <label>
        <input type="checkbox" checked={options.allow_external_analysis} disabled={sending || !runtime.external_analysis_allowed}
          onChange={(event) => select({ ...options, allow_external_analysis: event.target.checked })} />
        允许外部分析{!runtime.external_analysis_allowed && '（服务端未开放）'}
      </label>}
      <button className="nav-button" type="button" onClick={chat.refresh}>刷新模型状态</button>
      <span role="status">排队 {runtime.queue_depth}{runtime.models.map((model) => ` · ${describeModel(model)}`)}</span>
      {chat.error && <span role="alert">状态刷新失败：{chat.error}</span>}
      {!options.model_mode && <span role="alert">暂无可用模式</span>}
    </div>
  )
}

export function MessageSpeech({ chat, messageId }: { chat: ChatRuntime; messageId: string }) {
  const current = chat.speech?.messageId === messageId ? chat.speech : null
  return (
    <div className="message-speech">
      <button type="button" className="nav-button" disabled={chat.generating} onClick={() => void chat.speak(messageId)}>
        {current && chat.generating ? '语音生成中...' : '生成语音'}
      </button>
      {current?.error && <span role="alert">语音生成失败：{current.error}</span>}
      {current?.audio && <SpeechPlayer audio={current.audio} />}
    </div>
  )
}

function SpeechPlayer({ audio }: { audio: Blob }) {
  const player = useRef<HTMLAudioElement>(null)
  const [hint, setHint] = useState('')
  useEffect(() => {
    const element = player.current!
    const url = URL.createObjectURL(audio)
    element.src = url
    void element.play().catch(() => {
      if (element.src === url) setHint('未能自动播放，请手动播放')
    })
    return () => {
      element.pause()
      element.removeAttribute('src')
      URL.revokeObjectURL(url)
    }
  }, [audio])
  return <>
    <audio ref={player} controls aria-label="播放语音" onPlaying={() => setHint('')} />
    {hint && <span>{hint}</span>}
  </>
}
