import { useEffect, useState } from 'react'
import type {
  AdminKnowledge,
  AdminMemory,
  AdminOverview,
  AdminPersona,
  AdminProvider,
  AdminSession,
  AdminTrace,
  AdminWorker,
} from './api'
import { ApiClient, ApiError } from './api'

type AdminData = {
  overview: AdminOverview
  provider: AdminProvider
  workers: AdminWorker[]
  knowledge: AdminKnowledge[]
  memory: AdminMemory[]
  persona: AdminPersona[]
  sessions: AdminSession[]
  traces: AdminTrace[]
}

type AdminViewProps = {
  api: ApiClient
}

export function AdminView({ api }: AdminViewProps) {
  const [data, setData] = useState<AdminData | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const load = async () => {
      setError(null)
      try {
        const [overview, provider, workers, knowledge, memory, persona, sessions, traces] = await Promise.all([
          api.getAdminOverview(),
          api.getAdminProvider(),
          api.getAdminWorkers(),
          api.getAdminKnowledge(),
          api.getAdminMemory(),
          api.getAdminPersona(),
          api.getAdminSessions(),
          api.getAdminTraces(),
        ])
        if (!cancelled) {
          setData({ overview, provider, workers, knowledge, memory, persona, sessions, traces })
        }
      } catch (requestError) {
        if (!cancelled) {
          setError(requestError instanceof ApiError && requestError.status === 403 ? '没有管理后台权限。' : '管理数据加载失败。')
        }
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [api])

  if (error) {
    return <p className="error-banner" role="alert">{error}</p>
  }
  if (!data) {
    return <p className="status-copy admin-loading">正在加载管理概览...</p>
  }
  return <AdminDashboard data={data} />
}

export function AdminDashboard({ data }: { data: AdminData }) {
  const { overview, provider, workers, knowledge, memory, persona, sessions, traces } = data
  return (
    <div className="admin-view">
      <section className="admin-section">
        <div className="admin-heading">
          <div>
            <p className="eyebrow">只读</p>
            <h2>管理后台</h2>
          </div>
          <span className={`status-badge ${overview.readiness.status}`}>{overview.readiness.status}</span>
        </div>
        <div className="metric-grid">
          <Metric label="会话" value={overview.session_count} />
          <Metric label="消息" value={overview.message_count} />
          <Metric label="用户" value={overview.user_count} />
          <Metric label="Trace" value={overview.trace_count} />
          <Metric label="知识文档" value={overview.knowledge_document_count} />
          <Metric label="记忆" value={overview.memory_count} />
        </div>
      </section>

      <section className="admin-section two-column">
        <div>
          <h3>Provider</h3>
          <dl className="admin-details">
            <Detail label="模式" value={provider.mode} />
            <Detail label="就绪" value={provider.readiness} />
            <Detail label="Cloud 已配置" value={yesNo(provider.cloud_configured)} />
            <Detail label="本地 Worker" value={yesNo(provider.local_worker_enabled)} />
            <Detail label="Fallback" value={yesNo(provider.fallback_enabled)} />
          </dl>
        </div>
        <div>
          <h3>队列与 Worker</h3>
          <dl className="admin-details">
            <Detail label="队列" value={formatCountMap(overview.queue)} />
            <Detail label="Worker" value={formatCountMap(overview.worker_statuses)} />
          </dl>
        </div>
      </section>

      <AdminList title="Workers" empty="没有已注册 Worker。">
        {workers.map((worker) => (
          <article className="admin-row" key={worker.worker_id}>
            <strong>{worker.worker_id} · {worker.enabled ? '已启用' : '已禁用'}</strong>
            <span>{worker.effective_status}</span>
            <span>{worker.gpu_name || '未知 GPU'} · {worker.vram_total_mb != null ? `${worker.vram_total_mb} MB` : '显存未知'}{worker.vram_used_mb != null ? `（已用 ${worker.vram_used_mb} MB）` : ''}</span>
            <span>{formatWorkerModel(worker)}</span>
            <span>{worker.capabilities.join(', ') || '无能力声明'}</span>
          </article>
        ))}
      </AdminList>

      <AdminList title="Knowledge" empty="没有知识文档。">
        {knowledge.map((document) => (
          <article className="admin-row" key={document.id}>
            <strong>{document.source_uri}</strong>
            <span>v{document.version} · {document.chunk_count} chunks</span>
            <span>{document.preview}</span>
          </article>
        ))}
      </AdminList>

      <AdminList title="Memory" empty="没有可展示的记忆。">
        {memory.map((item) => (
          <article className="admin-row" key={item.id}>
            <strong>{item.type} · {item.scope}</strong>
            <span>{item.confirmed ? '已确认' : '待确认'}</span>
            <span>{item.preview}</span>
          </article>
        ))}
      </AdminList>

      <AdminList title="Persona" empty="没有 Persona 版本。">
        {persona.map((item) => (
          <article className="admin-row" key={item.id}>
            <strong>{item.display_name}</strong>
            <span>{item.persona_id} · {item.version}</span>
            <span>{item.is_active ? 'Active' : 'Inactive'}</span>
          </article>
        ))}
      </AdminList>

      <AdminList title="最近会话" empty="没有会话。">
        {sessions.map((item) => (
          <article className="admin-row" key={item.id}>
            <strong>{item.title || item.id}</strong>
            <span>{item.owner_display_name || '未关联用户'} · {item.message_count} messages</span>
            <span>{item.last_message_preview || '无消息'}</span>
          </article>
        ))}
      </AdminList>

      <AdminList title="最近 Trace" empty="没有 Trace。">
        {traces.map((trace) => (
          <article className="admin-row" key={trace.id}>
            <strong>{trace.provider || '未知 provider'}</strong>
            <span>{trace.runtime_mode || '未知模式'} · {trace.fallback_attempted ? 'Fallback' : 'Primary'}</span>
            <span>{formatCountMap(trace.timing)}</span>
          </article>
        ))}
      </AdminList>
    </div>
  )
}

function AdminList({ title, empty, children }: { title: string; empty: string; children: React.ReactNode }) {
  const rows = Array.isArray(children) ? children : [children]
  return (
    <section className="admin-section">
      <h3>{title}</h3>
      <div className="admin-list">{rows.length > 0 ? rows : <p className="status-copy">{empty}</p>}</div>
    </section>
  )
}

function Metric({ label, value }: { label: string; value: number }) {
  return <div className="metric"><span>{label}</span><strong>{value}</strong></div>
}

function Detail({ label, value }: { label: string; value: string }) {
  return <><dt>{label}</dt><dd>{value}</dd></>
}

function yesNo(value: boolean) {
  return value ? '是' : '否'
}

function formatWorkerModel(worker: AdminWorker) {
  if (worker.loaded_model) {
    return worker.loaded_model
  }
  const active = worker.enabled && ['ONLINE', 'BUSY'].includes(worker.effective_status)
  const hasStandbyCapability = Object.values(worker.capability_statuses ?? {}).some((state) =>
    ['available', 'running', 'loading', 'inferencing'].includes(state),
  ) || worker.capabilities.length > 0
  if (active && hasStandbyCapability) {
    return '待命（按需加载）'
  }
  return '未加载模型'
}

function formatCountMap(values: Record<string, number | null>) {
  const entries = Object.entries(values)
  return entries.length === 0 ? '无' : entries.map(([key, value]) => `${key}: ${value ?? 'n/a'}`).join(' · ')
}