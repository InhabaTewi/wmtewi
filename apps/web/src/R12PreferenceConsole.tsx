import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  ApiError,
  type ApiClient,
  type R12PreferenceConfig,
  type R12PreferenceEvaluation,
  type R12PreferenceFeedback,
  type R12PreferenceProfile,
  type R12TrainingDataset,
  type R12TrainingSample,
} from './api'

type Props = { api: ApiClient }

const sampleKinds: R12TrainingSample['sample_type'][] = ['sft', 'dpo', 'proactive', 'ranking']
const globalRuleKeys = new Set(['verbosity', 'tone', 'closing'])

const signalLabels: Record<string, string> = {
  verbosity: '详略',
  tone: '表达风格',
  closing: '结尾风格',
  accuracy: '事实校正',
  proactive: '主动发言',
  candidate_set: '候选集反馈',
}

const valueLabels: Record<string, string> = {
  concise: '偏好简洁',
  detailed: '偏好详细',
  natural_lively: '自然活泼',
  avoid_customer_service: '避免客服式结尾',
  careful_correction: '当前话题需谨慎核实',
  suppress: '偏好保持沉默',
  approved: '批准主动发言',
  rejected_all: '拒绝整组候选',
}

export function R12PreferenceConsole({ api }: Props) {
  const [profiles, setProfiles] = useState<R12PreferenceProfile[]>([])
  const [feedback, setFeedback] = useState<R12PreferenceFeedback[]>([])
  const [config, setConfig] = useState<R12PreferenceConfig | null>(null)
  const [samples, setSamples] = useState<R12TrainingSample[]>([])
  const [datasets, setDatasets] = useState<R12TrainingDataset[]>([])
  const [evaluations, setEvaluations] = useState<R12PreferenceEvaluation[]>([])
  const [metrics, setMetrics] = useState<Record<string, unknown>>({})
  const [datasetKind, setDatasetKind] = useState<R12TrainingSample['sample_type']>('sft')
  const [datasetVersion, setDatasetVersion] = useState('r12b-sft-v1')
  const [evalSeed, setEvalSeed] = useState('12')
  const [exported, setExported] = useState<R12TrainingDataset | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [nextProfiles, nextFeedback, nextConfig, nextSamples, nextDatasets, nextEvaluations, nextMetrics] =
        await Promise.all([
          api.listR12PreferenceProfiles(),
          api.listR12PreferenceFeedback(),
          api.getR12PreferenceConfig(),
          api.listR12TrainingSamples(),
          api.listR12TrainingDatasets(),
          api.listR12PreferenceEvaluations(),
          api.getR12PreferenceMetrics(),
        ])
      setProfiles(nextProfiles)
      setFeedback(nextFeedback)
      setConfig(nextConfig)
      setSamples(nextSamples)
      setDatasets(nextDatasets)
      setEvaluations(nextEvaluations)
      setMetrics(nextMetrics)
    } catch (requestError) {
      setError(formatError(requestError))
    } finally {
      setLoading(false)
    }
  }, [api])

  useEffect(() => {
    void load()
  }, [load])

  const saveConfig = async (value: Partial<R12PreferenceConfig>) => {
    if (!config) return
    try {
      const next = await api.setR12PreferenceConfig({
        ranking_enabled: value.ranking_enabled ?? config.ranking_enabled,
        prompt_adaptation_enabled: value.prompt_adaptation_enabled ?? config.prompt_adaptation_enabled,
      })
      setConfig(next)
      setNotice('下一轮候选策略开关已更新。')
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const reviewSample = async (sample: R12TrainingSample, approved: boolean) => {
    try {
      await api.decideR12TrainingSample(sample.id, approved)
      setNotice(approved ? '样本已批准，可纳入后续冻结版本。' : '样本已拒绝，不会进入训练数据。')
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const rollback = async (profile: R12PreferenceProfile, version: number) => {
    try {
      await api.rollbackR12Preference(profile.scope_type, profile.scope_key, version)
      setNotice(`偏好已回滚为历史版本 ${version} 的内容，并创建新版本。`)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const revoke = async (profile: R12PreferenceProfile) => {
    try {
      await api.revokeR12Preference(profile.scope_type, profile.scope_key)
      setNotice('偏好状态已撤销；历史版本仍保留供审计和回滚。')
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const approveGlobal = async (item: R12PreferenceFeedback, signalKey: string, signalValue: string) => {
    try {
      await api.approveR12GlobalPreference(item.review_feedback_id, signalKey, signalValue)
      setNotice('已将该规则作为经审核的全局表达偏好。')
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const freezeDataset = async (event: FormEvent) => {
    event.preventDefault()
    try {
      const dataset = await api.freezeR12TrainingDataset(datasetKind, datasetVersion.trim())
      setNotice(`已冻结 ${dataset.dataset_kind} ${dataset.version}；SHA-256 ${dataset.sha256}`)
      setExported(null)
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const exportDataset = async (dataset: R12TrainingDataset) => {
    try {
      setExported(await api.exportR12TrainingDataset(dataset.id))
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const runEvaluation = async (event: FormEvent) => {
    event.preventDefault()
    try {
      await api.runR12PreferenceEvaluation(Number(evalSeed))
      setNotice('固定合成评测已完成；结果只代表规则机制，不代表真实用户质量提升。')
      await load()
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  return (
    <section className="r12-preference-console" aria-label="R12-B 偏好学习与训练数据">
      <header className="r12-preference-header">
        <div>
          <p className="eyebrow">R12-B · 即时偏好学习</p>
          <h2>偏好与训练工厂</h2>
          <p>表达偏好需至少两次一致反馈后才参与排序或提示；全局规则须单独审批，训练样本默认待审。</p>
        </div>
        <button type="button" className="secondary-button" onClick={() => void load()} disabled={loading}>
          {loading ? '更新中…' : '刷新偏好数据'}
        </button>
      </header>
      {error && <p className="r12-alert error-banner" role="alert">{error}</p>}
      {notice && <p className="r12-alert" role="status">{notice}</p>}

      <section className="r12-review-card" aria-labelledby="r12b-policy-title">
        <h3 id="r12b-policy-title">在线策略</h3>
        <div className="r12b-policy-switches">
          <label><input
            type="checkbox"
            checked={config?.prompt_adaptation_enabled ?? true}
            onChange={(event) => void saveConfig({ prompt_adaptation_enabled: event.target.checked })}
          />下一轮生成注入偏好</label>
          <label><input
            type="checkbox"
            checked={config?.ranking_enabled ?? true}
            onChange={(event) => void saveConfig({ ranking_enabled: event.target.checked })}
          />启用规则候选排序</label>
          <span>排序器：{config?.ranker_version ?? 'r12b-rules-v2'}</span>
        </div>
      </section>

      <section className="r12-review-card" aria-labelledby="r12b-profiles-title">
        <h3 id="r12b-profiles-title">当前偏好画像</h3>
        <div className="r12b-profile-grid">
          {profiles.map((profile) => (
            <article className="r12b-profile" key={`${profile.scope_type}:${profile.scope_key}`}>
              <strong>{scopeLabel(profile.scope_type)} · v{profile.version}</strong>
              <small>匿名范围键 {profile.scope_key.slice(0, 12)}…{profile.expires_at ? ` · 到期 ${new Date(profile.expires_at).toLocaleDateString()}` : ''}</small>
              {renderProfileState(profile.state)}
              <div className="r12b-actions">
                {profile.history.filter((item) => item.version < profile.version).slice(0, 3).map((item) => (
                  <button
                    type="button"
                    className="secondary-button"
                    key={item.version}
                    onClick={() => void rollback(profile, item.version)}
                  >回滚到 v{item.version}</button>
                ))}
                <button type="button" className="danger-button" onClick={() => void revoke(profile)}>撤销当前偏好</button>
              </div>
            </article>
          ))}
          {profiles.length === 0 && <p className="r12-empty">尚无偏好反馈；原始聊天内容不会作为偏好画像保存。</p>}
        </div>
      </section>

      <section className="r12-review-card" aria-labelledby="r12b-feedback-title">
        <h3 id="r12b-feedback-title">最近反馈分析</h3>
        <ul className="r12b-feedback-list">
          {feedback.map((item) => (
            <li key={item.review_feedback_id}>
              <div>
                <strong>{item.decision_kind} · {topicLabel(item.topic_type)}</strong>
                <small>{new Date(item.created_at).toLocaleString()} · 反馈 {item.review_feedback_id.slice(0, 8)}</small>
                <div className="r12b-tags">
                  {(item.analysis.signals ?? []).map((signal) => (
                    <span key={`${signal.key}:${signal.value}:${signal.topic_type}`}>
                      {signalLabels[signal.key] ?? signal.key}：{valueLabels[signal.value] ?? signal.value} · {signal.topic_type}
                      {signal.topic_type !== 'general' && signal.topic_type !== '*' && globalRuleKeys.has(signal.key) && (
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() => void approveGlobal(item, signal.key, signal.value)}
                        >批准为全局规则</button>
                      )}
                    </span>
                  ))}
                  {(item.analysis.signals ?? []).length === 0 && <span>未提取可复用的表达偏好。</span>}
                </div>
              </div>
            </li>
          ))}
          {feedback.length === 0 && <li className="r12-empty">暂无已分析反馈。</li>}
        </ul>
      </section>

      <section className="r12-review-card" aria-labelledby="r12b-samples-title">
        <h3 id="r12b-samples-title">训练样本审核</h3>
        <p className="r12-meta">未选候选不会自动标记为错误；DPO 负例只来自审核者明确改写的原候选。</p>
        <div className="r12b-sample-grid">
          {samples.filter((sample) => sample.status === 'pending_review').map((sample) => (
            <article className="r12b-sample" key={sample.id}>
              <strong>{sample.sample_type.toUpperCase()} · 待审核</strong>
              <p>{sample.preview ?? '主动发言/沉默决策样本'}</p>
              <small>{sample.quality_flags.join(' · ')}</small>
              <div className="r12b-actions">
                <button type="button" onClick={() => void reviewSample(sample, true)}>批准样本</button>
                <button type="button" className="danger-button" onClick={() => void reviewSample(sample, false)}>拒绝样本</button>
              </div>
            </article>
          ))}
          {samples.every((sample) => sample.status !== 'pending_review') && <p className="r12-empty">没有待审核样本。</p>}
        </div>
      </section>

      <section className="r12-review-card" aria-labelledby="r12b-datasets-title">
        <h3 id="r12b-datasets-title">冻结数据集与导出</h3>
        <form className="r12b-freeze-form" onSubmit={(event) => void freezeDataset(event)}>
          <label>数据类型
            <select value={datasetKind} onChange={(event) => {
              const nextKind = event.target.value as R12TrainingSample['sample_type']
              setDatasetKind(nextKind)
              setDatasetVersion(`r12b-${nextKind}-v1`)
            }}>
              {sampleKinds.map((kind) => <option key={kind} value={kind}>{kind.toUpperCase()}</option>)}
            </select>
          </label>
          <label>不可变版本<input value={datasetVersion} onChange={(event) => setDatasetVersion(event.target.value)} required maxLength={128} /></label>
          <button type="submit">冻结已批准样本</button>
        </form>
        <ul className="r12b-dataset-list">
          {datasets.map((dataset) => (
            <li key={dataset.id}>
              <div>
                <strong>{dataset.dataset_kind.toUpperCase()} {dataset.version} · {dataset.sample_count} 条</strong>
                <small>SHA-256 {dataset.sha256} {dataset.local_model_dataset_id ? `· R10 ${dataset.local_model_dataset_id}` : ''}</small>
              </div>
              <button type="button" className="secondary-button" onClick={() => void exportDataset(dataset)}>核验并查看 JSONL</button>
            </li>
          ))}
          {datasets.length === 0 && <li className="r12-empty">尚无冻结版本。</li>}
        </ul>
        {exported && (
          <details className="r12-context" open>
            <summary>{exported.version} · SHA-256 {exported.sha256}</summary>
            <pre>{exported.jsonl_content}</pre>
          </details>
        )}
      </section>

      <section className="r12-review-card" aria-labelledby="r12b-evaluation-title">
        <h3 id="r12b-evaluation-title">固定集盲评与质量指标</h3>
        <form className="r12b-eval-form" onSubmit={(event) => void runEvaluation(event)}>
          <label>固定随机种子<input type="number" min="0" max="2147483647" value={evalSeed} onChange={(event) => setEvalSeed(event.target.value)} /></label>
          <button type="submit">运行合成盲评</button>
        </form>
        <p className="r12-meta">合成评测仅验证排序机制；真实 Persona 一致性和事实准确性需盲审标注。</p>
        <div className="r12b-metrics-grid" aria-label="真实审核数据指标">
          <Metric label="Top-1 选中率" value={metrics.top1_selection_rate} />
          <Metric label="Top-4 接受率" value={metrics.top4_acceptance_rate} />
          <Metric label="自由输入率" value={metrics.free_input_rate} />
          <Metric label="主动发言批准率" value={metrics.proactive_approval_rate} />
          <Metric label="候选重复率" value={metrics.candidate_duplicate_rate} />
          <Metric label="偏好更新延迟" value={metrics.preference_update_latency_ms} suffix=" ms" />
          <Metric label="Persona 一致性" value={metrics.persona_consistency} />
          <Metric label="事实准确性" value={metrics.factual_accuracy} />
        </div>
        {evaluations.map((evaluation) => (
          <div className="r12b-eval-result" key={evaluation.id}>
            <strong>固定集合 {evaluation.dataset_version} · seed {evaluation.seed} · 合成评测</strong>
            <div className="r12b-metrics-grid">
              {(['baseline', 'session', 'session_plus_history'] as const).map((variant) => {
                const values = evaluation.metrics[variant] as Record<string, unknown> | undefined
                return <Metric key={variant} label={`${variant} Top-1`} value={values?.top1_selection_rate} />
              })}
            </div>
          </div>
        ))}
        {evaluations.length === 0 && <p className="r12-empty">尚未运行固定集评测。</p>}
      </section>
    </section>
  )
}

function Metric({ label, value, suffix = '' }: { label: string; value: unknown; suffix?: string }) {
  const formatted = typeof value !== 'number'
    ? '暂无标注'
    : suffix
      ? `${value.toFixed(1)}${suffix}`
      : `${(value * 100).toFixed(1)}%`
  return <div className="r12b-metric"><small>{label}</small><strong>{formatted}</strong></div>
}

function renderProfileState(state: Record<string, unknown>) {
  const topics = state.topics && typeof state.topics === 'object'
    ? state.topics as Record<string, Record<string, Record<string, { weight?: number; observations?: number }>>>
    : {}
  const signals = Object.entries(topics).flatMap(([topic, values]) =>
    Object.entries(values).flatMap(([key, options]) =>
      Object.entries(options).map(([value, record]) => ({
        topic,
        key,
        value,
        weight: record.weight ?? 0,
        observations: record.observations ?? 0,
      })),
    ),
  )
  return (
    <ul className="r12b-profile-signals">
      {signals.map((signal) => (
        <li key={`${signal.topic}:${signal.key}:${signal.value}`}>
          {signalLabels[signal.key] ?? signal.key}：{valueLabels[signal.value] ?? signal.value}
          <small>{signal.topic} · 权重 {signal.weight.toFixed(2)} · {signal.observations} 次</small>
        </li>
      ))}
      {signals.length === 0 && <li>当前偏好为空</li>}
    </ul>
  )
}

function scopeLabel(scope: R12PreferenceProfile['scope_type']) {
  return { session: '会话临时', user: '用户', group_user: '群聊成员组合', global: '经审全局' }[scope]
}

function topicLabel(topic: string) {
  return { technical: '技术话题', creative: '创作话题', daily: '日常话题', knowledge: '知识问答', general: '通用' }[topic] ?? topic
}

function formatError(error: unknown) {
  if (error instanceof ApiError) return error.message
  return error instanceof Error ? error.message : '请求失败'
}
