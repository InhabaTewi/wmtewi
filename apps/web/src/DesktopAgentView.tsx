import { useCallback, useEffect, useMemo, useState } from 'react'
import './DesktopAgentView.css'

type DesktopMode = 'autonomous' | 'collaborative' | 'observe'

type WindowInfo = {
  handle: number
  process_id: number
  title: string
  bounds: { left: number; top: number; right: number; bottom: number }
  dpi: number
}

type ElementInfo = {
  automation_id: string
  name: string
  control_type: string
  enabled: boolean
  offscreen: boolean
}

type PlannedAction = {
  action: string
  automation_id: string | null
  element_name: string | null
  control_type: string | null
  text: string | null
  key_combo: string | null
  expected_element_id: string | null
  rationale: string
  expected_result: string
  requires_confirmation: boolean
  completion_check: string
  failure_strategy: 'reobserve_and_replan' | 'stop_safely'
}

type ActionTrace = {
  action: string
  permission: string
  status: string
  verification: string | null
  user_confirmed: boolean
  error_code: string | null
  created_at: string
}

type TaskSnapshot = {
  id: string
  mode: DesktopMode
  status: string
  window: WindowInfo
  observation: { elements: ElementInfo[]; state_fingerprint: string } | null
  plan_summary: string
  plan: PlannedAction[]
  current_step: number
  completed_steps: number
  max_steps: number
  remaining_seconds: number
  control_authorized: boolean
  pending_action_id: string | null
  model_id: string
  model_trace_id: string | null
  last_error: string | null
  logs: ActionTrace[]
}

type AgentHealth = {
  status: string
  planner_ready: boolean
  model_id: string
  planner_type: string
  screen_perception: string
  outbound_actions: string
}

const TASK_STORAGE_KEY = 'wmtewi.desktop-agent.task-id'
const ACTION_HEADER = { 'X-WMTEWI-Desktop-Action': 'user-initiated' }

function statusLabel(status: string): string {
  const labels: Record<string, string> = {
    planned: '已规划',
    running: '正在执行',
    guidance_ready: '观察建议已就绪',
    awaiting_approval: '等待人工确认',
    paused: '已暂停',
    taken_over: '用户已接管',
    completed: '已完成',
    failed: '失败',
    uncertain: '结果不确定',
    stopped: '已停止',
  }
  return labels[status] ?? status
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (init?.method && init.method !== 'GET') {
    headers.set('X-WMTEWI-Desktop-Action', 'user-initiated')
  }
  const response = await fetch(path, {
    ...init,
    headers,
  })
  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const body = await response.json() as { detail?: string }
      if (body.detail) detail = body.detail
    } catch {
      // Keep the HTTP status when the server does not return JSON.
    }
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

export function DesktopAgentView() {
  const [health, setHealth] = useState<AgentHealth | null>(null)
  const [windows, setWindows] = useState<WindowInfo[]>([])
  const [selectedHandle, setSelectedHandle] = useState('')
  const [mode, setMode] = useState<DesktopMode>('observe')
  const [goal, setGoal] = useState('')
  const [authorizeControl, setAuthorizeControl] = useState(false)
  const [correctionGoal, setCorrectionGoal] = useState('')
  const [authorizeCorrection, setAuthorizeCorrection] = useState(false)
  const [task, setTask] = useState<TaskSnapshot | null>(null)
  const [observation, setObservation] = useState<TaskSnapshot['observation']>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setError(null)
    try {
      const [nextHealth, nextWindows] = await Promise.all([
        requestJson<AgentHealth>('/desktop-agent/health'),
        requestJson<WindowInfo[]>('/desktop-agent/windows'),
      ])
      setHealth(nextHealth)
      setWindows(nextWindows)
      setSelectedHandle((current) => current || String(nextWindows[0]?.handle ?? ''))
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '本地桌面服务不可用')
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    const taskId = sessionStorage.getItem(TASK_STORAGE_KEY)
    if (!taskId) return
    let cancelled = false
    void requestJson<TaskSnapshot>(`/desktop-agent/sessions/${taskId}`)
      .then((restored) => {
        if (cancelled) return
        setTask(restored)
        setObservation(restored.observation)
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        sessionStorage.removeItem(TASK_STORAGE_KEY)
        setError(requestError instanceof Error ? requestError.message : '无法恢复桌面任务')
      })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (task?.id) sessionStorage.setItem(TASK_STORAGE_KEY, task.id)
  }, [task?.id])

  useEffect(() => {
    if (!task || ['completed', 'failed', 'stopped', 'uncertain', 'taken_over', 'guidance_ready'].includes(task.status)) {
      return
    }
    let cancelled = false
    const poll = async () => {
      try {
        const next = await requestJson<TaskSnapshot>(`/desktop-agent/sessions/${task.id}`)
        if (!cancelled) {
          setTask(next)
          setObservation(next.observation)
        }
      } catch (requestError) {
        if (!cancelled) {
          setError(requestError instanceof Error ? requestError.message : '任务状态读取失败')
        }
      }
    }
    const timer = window.setInterval(() => void poll(), 500)
    void poll()
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [task?.id, task?.status])

  const screenshotUrl = useMemo(
    () => task ? `/desktop-agent/sessions/${task.id}/screenshot?state=${task.observation?.state_fingerprint ?? ''}` : '',
    [task?.id, task?.observation?.state_fingerprint],
  )

  const submitTask = async () => {
    if (!selectedHandle || !goal.trim()) return
    setLoading(true)
    setError(null)
    try {
      const next = await requestJson<TaskSnapshot>('/desktop-agent/sessions', {
        method: 'POST',
        headers: ACTION_HEADER,
        body: JSON.stringify({
          goal: goal.trim(),
          mode,
          window_handle: Number(selectedHandle),
          authorize_control: mode === 'observe' ? false : authorizeControl,
          max_steps: 8,
          timeout_seconds: 90,
        }),
      })
      setTask(next)
      setObservation(next.observation)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '任务未能启动')
    } finally {
      setLoading(false)
    }
  }

  const taskCommand = async (command: string, body?: object) => {
    if (!task) return
    setError(null)
    try {
      const next = await requestJson<TaskSnapshot>(
        `/desktop-agent/sessions/${task.id}/${command}`,
        {
          method: 'POST',
          headers: ACTION_HEADER,
          ...(body ? { body: JSON.stringify(body) } : {}),
        },
      )
      setTask(next)
      setObservation(next.observation)
      if (command === 'correct-goal') {
        setCorrectionGoal('')
        setAuthorizeCorrection(false)
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '桌面操作未完成')
    }
  }

  const refreshObservation = async () => {
    if (!task) return
    setError(null)
    try {
      const next = await requestJson<TaskSnapshot['observation']>(
        `/desktop-agent/sessions/${task.id}/observation`,
      )
      setObservation(next)
      setTask((current) => current ? { ...current, observation: next } : current)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '屏幕观察失败')
    }
  }

  const activeWindow = windows.find((item) => String(item.handle) === selectedHandle)
  const canStart = Boolean(health?.planner_ready && selectedHandle && goal.trim() && !loading)
  const terminal = task && ['completed', 'failed', 'stopped', 'uncertain', 'taken_over', 'guidance_ready'].includes(task.status)
  const pendingAction = task?.plan[Math.min(task.current_step, task.plan.length - 1)]

  return (
    <section className="desktop-agent-view" aria-label="Windows Desktop Agent">
      <header className="desktop-agent-header">
        <div>
          <p className="eyebrow">R12-C · 本地桌面控制</p>
          <h2>Windows Desktop Agent</h2>
          <p>只通过 Windows UI Automation 读取结构化控件；截图和界面文本不发送至外部 Provider。</p>
        </div>
        <button type="button" className="desktop-secondary-button" onClick={() => void refresh()}>
          刷新窗口
        </button>
      </header>

      <div className="desktop-agent-notice">
        <strong>安全边界</strong>
        <span>仅限所选窗口；观察模式在执行层拒绝输入；危险操作被拒绝，提交类操作必须逐项人工确认。没有 QQ/外发动作或系统命令接口。</span>
      </div>

      <section className="desktop-agent-setup" aria-label="任务设置">
        <label>
          运行模式
          <select value={mode} onChange={(event) => setMode(event.target.value as DesktopMode)} disabled={Boolean(task && !terminal)}>
            <option value="autonomous" disabled>自主复杂任务（安全边界未完成，暂不可用）</option>
            <option value="collaborative">实时协作（每步确认）</option>
            <option value="observe">观察指导（只读）</option>
          </select>
        </label>
        <label>
          目标窗口
          <select value={selectedHandle} onChange={(event) => setSelectedHandle(event.target.value)} disabled={Boolean(task && !terminal)}>
            <option value="">选择一个可见窗口</option>
            {windows.map((item) => (
              <option key={item.handle} value={item.handle}>
                {item.title} · PID {item.process_id}
              </option>
            ))}
          </select>
        </label>
        {activeWindow && (
          <p className="desktop-window-meta">
            HWND {activeWindow.handle} · {activeWindow.bounds.right - activeWindow.bounds.left}×{activeWindow.bounds.bottom - activeWindow.bounds.top} · DPI {activeWindow.dpi}
          </p>
        )}
        <label>
          任务目标
          <textarea
            value={goal}
            onChange={(event) => setGoal(event.target.value)}
            maxLength={2000}
            placeholder="描述要在所选窗口中完成的操作"
            disabled={Boolean(task && !terminal)}
          />
        </label>
        {mode !== 'observe' && (
          <label className="desktop-agent-consent">
            <input
              type="checkbox"
              checked={authorizeControl}
              onChange={(event) => setAuthorizeControl(event.target.checked)}
              disabled={Boolean(task && !terminal)}
            />
            我授权本次任务在所选窗口内使用鼠标和键盘；敏感步骤仍需单独确认。
          </label>
        )}
        <div className="desktop-agent-actions">
          <button type="button" onClick={() => void submitTask()} disabled={!canStart}>
            {loading ? '正在规划…' : '启动任务'}
          </button>
          {task && (
            <button type="button" className="desktop-secondary-button" onClick={() => void refreshObservation()}>
              重新观察
            </button>
          )}
        </div>
        {!health?.planner_ready && <p className="desktop-agent-warning" role="status">本地规划器未配置；未启动任何动作。</p>}
        {health && (
          <p className="desktop-agent-meta">
            规划器：{health.planner_type === 'local_qwen' ? `本机 Qwen · ${health.model_id}` : health.model_id}
            {' · '}感知：UIA 结构化信息（不支持图像理解）
          </p>
        )}
      </section>

      {error && <p className="desktop-agent-error" role="alert">{error}</p>}

      {task && (
        <div className="desktop-agent-grid">
          <section className="desktop-agent-panel" aria-label="当前任务">
            <div className="desktop-agent-panel-heading">
              <div>
                <h3>任务进度</h3>
                <p>{task.plan_summary}</p>
              </div>
              <span className={`desktop-agent-status status-${task.status}`}>{statusLabel(task.status)}</span>
            </div>
            <p className="desktop-agent-meta">
              已完成 {task.completed_steps}/{task.max_steps} 步 · 剩余 {task.remaining_seconds}s · {task.mode}
            </p>
            <ol className="desktop-agent-plan">
              {task.plan.map((step, index) => (
                <li key={`${index}-${step.action}`} className={index < task.current_step ? 'done' : index === task.current_step ? 'current' : ''}>
                  <strong>{index + 1}. {step.action}</strong>
                  <span>{step.element_name || step.automation_id || '无控件目标'}{step.text ? ` · ${step.text}` : ''}</span>
                  {step.rationale && <small>{step.rationale}</small>}
                  {step.expected_result && <small>预期：{step.expected_result}</small>}
                  {step.completion_check && <small>完成检查：{step.completion_check}</small>}
                  {step.requires_confirmation && <small>此动作需要单独人工确认</small>}
                </li>
              ))}
            </ol>
            {task.status === 'awaiting_approval' && task.pending_action_id && pendingAction && (
              <div className="desktop-agent-confirm" role="alert">
                <strong>等待人工确认</strong>
                <span>{pendingAction.action} · {pendingAction.element_name || pendingAction.automation_id}</span>
                {pendingAction.text && <code>{pendingAction.text}</code>}
                <div className="desktop-agent-actions">
                  <button type="button" onClick={() => void taskCommand('approve', { action_id: task.pending_action_id, approve: true })}>确认此动作</button>
                  <button type="button" className="desktop-danger-button" onClick={() => void taskCommand('approve', { action_id: task.pending_action_id, approve: false })}>拒绝并停止</button>
                </div>
              </div>
            )}
            {task.last_error && <p className="desktop-agent-error" role="status">停止原因：{task.last_error}</p>}
            {!terminal && (
              <div className="desktop-agent-correction">
                <strong>修正任务目标</strong>
                <textarea
                  value={correctionGoal}
                  onChange={(event) => setCorrectionGoal(event.target.value)}
                  maxLength={2000}
                  placeholder="输入修正后的目标；旧计划会先停止并重新观察"
                />
                {task.mode !== 'observe' && (
                  <label>
                    <input
                      type="checkbox"
                      checked={authorizeCorrection}
                      onChange={(event) => setAuthorizeCorrection(event.target.checked)}
                    />
                    我授权按修正后的目标继续操作所选窗口。
                  </label>
                )}
                <button
                  type="button"
                  className="desktop-secondary-button"
                  disabled={!correctionGoal.trim() || (task.mode !== 'observe' && !authorizeCorrection)}
                  onClick={() => void taskCommand('correct-goal', {
                    goal: correctionGoal.trim(),
                    reauthorize_control: task.mode === 'observe' ? false : authorizeCorrection,
                  })}
                >
                  停止旧计划并重新规划
                </button>
              </div>
            )}
            <div className="desktop-agent-actions">
              <button type="button" className="desktop-secondary-button" disabled={Boolean(terminal)} onClick={() => void taskCommand('pause')}>暂停</button>
              <button type="button" className="desktop-secondary-button" disabled={task.status !== 'paused'} onClick={() => void taskCommand('resume', { reauthorize_control: false })}>继续</button>
              <button type="button" className="desktop-secondary-button" disabled={Boolean(terminal)} onClick={() => void taskCommand('takeover')}>接管</button>
              <button type="button" className="desktop-danger-button" disabled={Boolean(terminal)} onClick={() => void taskCommand('stop')}>停止</button>
              <button type="button" className="desktop-emergency-button" disabled={Boolean(terminal)} onClick={() => void taskCommand('emergency-stop')}>紧急停止</button>
              {task.status === 'taken_over' && (
                <button type="button" onClick={() => void taskCommand('resume', { reauthorize_control: true })}>重新授权并重新规划</button>
              )}
            </div>
          </section>

          <section className="desktop-agent-panel" aria-label="屏幕观察">
            <div className="desktop-agent-panel-heading">
              <div>
                <h3>所选窗口观察</h3>
                <p>{task.window.title} · UIA-only · 不保存截图</p>
              </div>
            </div>
            <img className="desktop-agent-screenshot" src={screenshotUrl} alt="所选窗口的本地截图预览" />
            <details>
              <summary>UI Automation 元素 ({observation?.elements.length ?? 0})</summary>
              <ul className="desktop-agent-elements">
                {(observation?.elements ?? []).slice(0, 100).map((element, index) => (
                  <li key={`${element.automation_id}-${index}`}>
                    <strong>{element.name || '（无名称）'}</strong>
                    <span>{element.control_type} · {element.automation_id || '无 AutomationId'}{element.offscreen ? ' · 屏外' : ''}</span>
                  </li>
                ))}
              </ul>
            </details>
          </section>

          <section className="desktop-agent-panel desktop-agent-log" aria-label="执行审计">
            <h3>执行 Trace（仅元数据与哈希）</h3>
            {task.logs.length === 0 ? <p>尚无输入动作。</p> : (
              <ol>
                {task.logs.map((item) => (
                  <li key={`${item.action}-${item.created_at}`}>
                    <strong>{item.action} · {item.status} · {item.permission}</strong>
                    <span>{item.verification ?? '等待验证'}{item.error_code ? ` · ${item.error_code}` : ''}{item.user_confirmed ? ' · 人工确认' : ''}</span>
                  </li>
                ))}
              </ol>
            )}
            <p className="desktop-agent-meta">模型 Trace：{task.model_trace_id ?? '无'} · 界面值不写入审计日志。</p>
          </section>
        </div>
      )}
    </section>
  )
}
