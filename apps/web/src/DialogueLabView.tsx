import { useEffect, useState } from 'react'
import type { DialogueLabCapability, DialogueLabOverview } from './api'
import { ApiClient, ApiError } from './api'
import { CharacterLibrary } from './CharacterLibrary'
import { DialogueDebugPanel } from './DialogueDebugPanel'
import { MemoryWorkspace } from './MemoryWorkspace'
import { SearchConsole } from './SearchConsole'
import { SharedConfigPanel } from './SharedConfigPanel'

type DialogueLabViewProps = {
  api: ApiClient
}

export function DialogueLabView({ api }: DialogueLabViewProps) {
  const [capabilities, setCapabilities] = useState<DialogueLabCapability[]>([])
  const [overview, setOverview] = useState<DialogueLabOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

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
          setError(requestError instanceof ApiError && requestError.status === 403 ? '没有 Dialogue Lab 管理权限。' : 'Dialogue Lab 数据加载失败。')
        }
      }
    }
    void load()
    return () => { cancelled = true }
  }, [api])

  if (error) return <p className="error-banner" role="alert">{error}</p>
  if (!overview) return <p className="status-copy dialogue-loading">正在加载 Dialogue Lab...</p>

  const grouped = capabilities.reduce<Record<string, DialogueLabCapability[]>>((result, capability) => {
    result[capability.domain] = [...(result[capability.domain] || []), capability]
    return result
  }, {})
  return (
    <div className="dialogue-lab-view">
      <section className="dialogue-lab-header">
        <div>
          <p className="eyebrow">Admin only · Read only</p>
          <h2>Dialogue Lab</h2>
          <p>旧版任务能力覆盖与新版安全架构状态。敏感 Prompt、请求和密钥不会在此显示。</p>
        </div>
        <span className={`status-badge ${overview.readiness.status}`}>{overview.readiness.status}</span>
      </section>

      <section aria-label="能力覆盖总览" className="dialogue-summary">
        <h3>能力覆盖总览</h3>
        <div className="metric-grid">
          <Metric label="能力" value={overview.capability_count} />
          <Metric label="当前可用" value={overview.enabled_count} />
          <Metric label="后续阶段" value={overview.planned_count} />
          <Metric label="Persona" value={overview.persona_count} />
          <Metric label="Memory" value={overview.memory_count} />
          <Metric label="Knowledge" value={overview.knowledge_document_count} />
        </div>
      </section>

      <DialogueDebugPanel api={api} />
      <SearchConsole api={api} />

      <CharacterLibrary api={api} />
      <SharedConfigPanel api={api} />
      <MemoryWorkspace api={api} />

      {Object.entries(grouped).map(([domain, entries]) => (
        <section className="dialogue-domain" key={domain} aria-label={domain}>
          <h3>{domain}</h3>
          <div className="capability-grid">
            {entries.map((capability) => <DialogueLabCapabilityCard capability={capability} key={capability.id} />)}
          </div>
        </section>
      ))}
    </div>
  )
}

export function DialogueLabCapabilityCard({ capability }: { capability: DialogueLabCapability }) {
  return <article className="capability-card">
    <div className="capability-title"><h4>{capability.title}</h4><span className={`capability-status ${capability.status}`}>{capability.status}</span></div>
    <p><strong>Legacy:</strong> {capability.legacy_baseline}</p>
    <p><strong>New:</strong> {capability.new_enhancement}</p>
    <p className="capability-meta">Stage {capability.target_stage} · risk {capability.risk_level} · {capability.redaction_required ? 'redacted' : 'standard'}</p>
    {!capability.enabled && <button type="button" disabled title={`${capability.title} — planned in ${capability.target_stage}`}>{capability.title} — planned in {capability.target_stage}</button>}
  </article>
}

function Metric({ label, value }: { label: string; value: number }) {
  return <div className="metric"><span>{label}</span><strong>{value}</strong></div>
}