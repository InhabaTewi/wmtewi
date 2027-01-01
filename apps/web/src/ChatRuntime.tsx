import { useEffect, useRef, useState } from 'react'
import type { ModelMode, ModelRuntime } from './api'
import type { ChatRuntime } from './useChatRuntime'

const modeLabels: Record<ModelMode, string> = {
  LOCAL_ONLY: '仅本地',
  EXTERNAL_ONLY: '仅外部',
  HYBRID_AGENT: '混合代理',
}

const stateLabels: Record<string, string> = {
  REGISTERED: '待命（按需加载）',
  LOADING: '加载中',
  READY: '就绪',
  INFERENCING: '推理中',
  DRAINING: '释放中',
  OFFLINE: '离线',
}

function describeModel(model: ModelRuntime['models'][number]) {
  const state = model.state === 'LOADING'
    ? stateLabels.LOADING
    : model.active_requests > 0
      ? `推理中 × ${model.active_requests}`
      : stateLabels[model.state] ?? ''
  const loaded = model.loaded_model ? `(${model.loaded_model})` : ''
  return [model.model_type, model.state, state, loaded, model.voice_name, !model.available && '不可用'].filter(Boolean).join(' ')
}

function describeGpu(gpu: ModelRuntime['gpu']): string {
  if (!gpu) return ''
  const parts: string[] = []
  if (gpu.name) parts.push(gpu.name)
  if (gpu.used_mib != null && gpu.total_mib != null) {
    parts.push(`显存 ${gpu.used_mib}/${gpu.total_mib} MiB`)
  } else if (gpu.used_mib != null && gpu.free_mib != null) {
    parts.push(`显存已用 ${gpu.used_mib} MiB / 可用 ${gpu.free_mib} MiB`)
  }
  return parts.join(' · ')
}

export function ChatRuntimeControls({ chat, sending }: { chat: ChatRuntime; sending: boolean }) {
  const { runtime, options, select } = chat
  const gpuSummary = describeGpu(runtime.gpu)
  return (
    <div className="chat-runtime">
      {!runtime.managed_models && <><label>模型模式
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
      </label>}</>}
      <button className="nav-button" type="button" onClick={chat.refresh}>刷新模型状态</button>
      <span role="status">
        排队 {runtime.queue_depth}
        {runtime.models.map((model) => ` · ${describeModel(model)}`)}
        {gpuSummary ? ` · ${gpuSummary}` : ''}
      </span>
      {chat.error && <span role="alert">状态刷新失败：{chat.error}</span>}
      {!runtime.managed_models && !options.model_mode && <span role="alert">暂无可用模式</span>}
    </div>
  )
}

export function MessageSpeech({ chat, messageId }: { chat: ChatRuntime; messageId: string }) {
  const current = chat.speech?.messageId === messageId ? chat.speech : null
  const tts = chat.runtime.models.find((model) => model.model_type === 'tts')
  return (
    <div className="message-speech">
      <button type="button" className="nav-button" disabled={chat.generating || tts?.available === false ||
        (chat.runtime.managed_models === true && !tts)} onClick={() => void chat.speak(messageId)}>
        {current && chat.generating ? '语音生成中...' : '生成语音'}
      </button>
      {current?.error && <span role="alert">语音生成失败：{current.error}</span>}
      {current?.audio && <SpeechPlayer audio={current.audio} />}
    </div>
  )
}

export function SpeechPlayer({ audio }: { audio: Blob[] }) {
  const player = useRef<HTMLAudioElement>(null)
  const playbackGen = useRef(0)
  const stopped = useRef(false)
  const [index, setIndex] = useState(0)
  const [hint, setHint] = useState('')
  const [urls, setUrls] = useState<string[]>([])

  useEffect(() => {
    const element = player.current
    const created = audio.map((blob) => URL.createObjectURL(blob))
    setUrls(created)
    return () => {
      playbackGen.current += 1
      stopped.current = true
      if (element) {
        element.pause()
        element.removeAttribute('src')
        if (typeof element.load === 'function') {
          try {
            element.load()
          } catch {
            // jsdom/non-media environments may not implement HTMLMediaElement.load
          }
        }
      }
      created.forEach((url) => URL.revokeObjectURL(url))
    }
  }, [audio])

  useEffect(() => {
    const element = player.current
    if (!element || !urls.length) return
    const gen = ++playbackGen.current
    stopped.current = false
    setIndex(0)
    setHint('')
    element.src = urls[0]
    element.currentTime = 0
    void element.play().catch(() => {
      if (playbackGen.current === gen && !stopped.current && element.src === urls[0]) {
        setHint('未能自动播放，请手动播放')
      }
    })
  }, [urls])

  const advance = () => {
    if (stopped.current) return
    const element = player.current
    if (!element) return
    const next = index + 1
    if (next < urls.length) {
      const gen = ++playbackGen.current
      setIndex(next)
      element.src = urls[next]
      element.currentTime = 0
      void element.play().catch(() => {
        if (playbackGen.current === gen && !stopped.current) {
          setHint('未能自动播放，请手动播放')
        }
      })
    }
  }

  const stopPlayback = () => {
    playbackGen.current += 1
    stopped.current = true
    setHint('')
    setIndex(0)
    const element = player.current
    if (!element) return
    element.pause()
    if (urls[0]) {
      element.src = urls[0]
    }
    element.currentTime = 0
    if (typeof element.load === 'function') {
      try {
        element.load()
      } catch {
        // jsdom/non-media environments may not implement HTMLMediaElement.load
      }
    }
  }

  const handlePlay = () => {
    stopped.current = false
    setHint('')
  }

  return <>
    <audio ref={player} controls aria-label="播放语音" onEnded={advance} onPlay={handlePlay} onPlaying={handlePlay} />
    <button type="button" onClick={stopPlayback}>停止语音</button>
    {urls.length > 1 && <span role="status">语音进度：第 {index + 1} / {urls.length} 段</span>}
    {hint && <span>{hint}</span>}
  </>
}
