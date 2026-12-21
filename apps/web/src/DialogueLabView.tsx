import { useEffect, useState } from 'react'
import type { DialogueLabCapability, DialogueLabOverview } from './api'
import { ApiClient, ApiError } from './api'
import { CharacterLibrary } from './CharacterLibrary'
import { DialogueDebugPanel } from './DialogueDebugPanel'
import { MemoryWorkspace } from './MemoryWorkspace'
import { QQLoginPanel } from './QQLoginPanel'
import { SearchConsole } from './SearchConsole'
import { SharedConfigPanel } from './SharedConfigPanel'

type DialogueLabViewProps = {
  api: ApiClient
}

type WorkspaceTab = 'overview' | 'qq' | 'dialogue' | 'memory' | 'tools'

const WORKSPACE_TABS: { id: WorkspaceTab; label: string; description: string }[] = [
  { id: 'overview', label: '总览', description: '运行状态与能力概览' },
  { id: 'qq', label: 'QQ 运行配置', description: '扫码登录与运行状态' },
  { id: 'dialogue', label: '对话配置', description: '角色、模型与调试会话' },
  { id: 'memory', label: '记忆工作区', description: '记忆资产与安全编辑' },
  { id: 'tools', label: '工具集合', description: '检索与辅助工具' },
]

export function DialogueLabView({ api }: DialogueLabViewProps) {
  const [capabilities, setCapabilities] = useState<DialogueLabCapability[]>([])
  const [overview, setOverview] = useState<DialogueLabOverview | null>(null)
  const [error, setError] = useState<string | null>(null)
    const [activeTab, setActiveTab] = useState<WorkspaceTab>(() => window.location.hash === '#/dialogue-lab/qq' ? 'qq' : 'overview')

  useEffect(() => {
    let cancelled = false
    const load = async () => {
      try {
        const [nextCapabilities, nextOverview] = await Promise.all([
          api.getDialogueLabCapabilities(),
          api.getDialogueLabOverview(),
        ])
        if (!cancelled) {
          setCapabilities(nextCapabilities)
          setOverview(nextOverview)
        }
      } catch (requestError) {
        if (!cancelled) {
          setError(requestError instanceof ApiError && requestError.status === 403 ? '没有对话实验室管理权限。' : '对话实验室数据加载失败。')
        }
      }
    }
    void load()
    return () => { cancelled = true }
  }, [api])

  if (error) return <p className="error-banner" role="alert">{error}</p>
  if (!overview) return <p className="status-copy dialogue-loading">正在加载对话实验室...</p>

  const grouped = capabilities.reduce<Record<string, DialogueLabCapability[]>>((result, capability) => {
    result[capability.domain] = [...(result[capability.domain] || []), capability]
    return result
  }, {})
  return (
    <div className="dialogue-lab-view">
      <section className="dialogue-lab-header">
        <div>
          <p className="eyebrow">仅管理员 · 只读</p>
          <h2>对话实验室</h2>
          <p>旧版任务能力覆盖与新版安全架构状态。敏感提示词、请求和密钥不会在此显示。</p>
        </div>
        <span className={`status-badge ${overview.readiness.status}`}>{overview.readiness.status}</span>
      </section>

      <nav className="dialogue-workspace-nav" aria-label="对话实验室工作区">
        {WORKSPACE_TABS.map((tab) => <button type="button" key={tab.id} className={activeTab === tab.id ? 'workspace-nav-button active' : 'workspace-nav-button'} onClick={() => setActiveTab(tab.id)}><strong>{tab.label}</strong><span>{tab.description}</span></button>)}
      </nav>

      <div className="dialogue-workspace-stack">
        {activeTab === 'overview' && <>
          <section aria-label="能力覆盖总览" className="dialogue-summary dialogue-quick-status">
            <h3>能力覆盖总览</h3>
            <div className="metric-grid">
              <Metric label="能力" value={overview.capability_count} />
              <Metric label="当前可用" value={overview.enabled_count} />
              <Metric label="后续阶段" value={overview.planned_count} />
              <Metric label="角色" value={overview.persona_count} />
              <Metric label="记忆" value={overview.memory_count} />
              <Metric label="知识" value={overview.knowledge_document_count} />
            </div>
          </section>
          {Object.entries(grouped).map(([domain, entries]) => (
            <section className="dialogue-domain" key={domain} aria-label={domain}>
              <h3>{domain}</h3>
              <div className="capability-grid">
                {entries.map((capability) => <DialogueLabCapabilityCard capability={capability} key={capability.id} />)}
              </div>
            </section>
          ))}
        </>}
        {activeTab === 'qq' && <QQLoginPanel api={api} />}
        {activeTab === 'dialogue' && <><DialogueDebugPanel api={api} /><CharacterLibrary api={api} /><SharedConfigPanel api={api} /></>}
        {activeTab === 'memory' && <MemoryWorkspace api={api} />}
        {activeTab === 'tools' && <SearchConsole api={api} />}
      </div>
    </div>
  )
}

export function DialogueLabCapabilityCard({ capability }: { capability: DialogueLabCapability }) {
  return <article className="capability-card">
    <div className="capability-title"><h4>{capability.title}</h4><span className={`capability-status ${capability.status}`}>{capability.status}</span></div>
    <p><strong>旧版：</strong> {capability.legacy_baseline}</p>
    <p><strong>新版：</strong> {capability.new_enhancement}</p>
    <p className="capability-meta">阶段 {capability.target_stage} · 风险 {capability.risk_level} · {capability.redaction_required ? '已脱敏' : '标准'}</p>
    {!capability.enabled && <button type="button" disabled title={`${capability.title} — 计划于 ${capability.target_stage}`}>{capability.title} — 计划于 {capability.target_stage}</button>}
  </article>
}

function Metric({ label, value }: { label: string; value: number }) {
  return <div className="metric"><span>{label}</span><strong>{value}</strong></div>
}