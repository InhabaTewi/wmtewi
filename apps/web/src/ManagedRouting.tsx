import { useEffect, useState } from 'react'
import type { ApiClient, ChatModelOptions, Consent, DataScope, ExternalUsage, ModelCatalogItem, RoutingOptions } from './api'

const defaultRouting: RoutingOptions = { mode: 'LOCAL_ONLY', model: null, assist: 'off', wait_seconds: 8 }
const scopes: Record<DataScope, string> = {
  question: '当前问题', history: '当前会话中你发送的消息', memory: '个人长期记忆', knowledge: '私人文档检索片段',
  file: '选定文档的解析全文', profile: '显示名称', persona: '对外角色简介',
}

export function ManagedRouting({ api, sid, pending, once, setOptions }: {
  api: ApiClient; sid: string; pending: boolean; once?: DataScope[]; setOptions: (options: ChatModelOptions) => void
}) {
  const [models, setModels] = useState<ModelCatalogItem[]>([])
  const [loaded, setLoaded] = useState(false)
  const [routing, setRouting] = useState<RoutingOptions>(defaultRouting)
  const [checked, setChecked] = useState<DataScope[]>([])
  const [granted, setGranted] = useState<DataScope[]>([])
  const [usage, setUsage] = useState<ExternalUsage[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  const external = routing.mode !== 'LOCAL_ONLY'
  const eligible = models.filter((item) => item.modes.some((mode) => mode === routing.mode))
  const model = eligible.find((item) => item.id === routing.model)
    ?? (!routing.model ? eligible.find((item) => item.default_for.some((mode) => mode === routing.mode)) : undefined)

  function choice(value: RoutingOptions, once?: Consent) {
    setRouting(value)
    setOptions({ model_mode: value.mode, allow_external_analysis: false, routing: value,
      consent_once: once?.scopes, consent_revision: once?.target_revision })
  }

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([api.modelCatalog(controller.signal), api.modelPreferences(sid, controller.signal)]).then(([catalog, saved]) => {
      if (controller.signal.aborted) return
      setModels(catalog.models)
      setRouting(saved)
      setOptions({ model_mode: saved.mode, allow_external_analysis: false, routing: saved })
      setLoaded(true)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '模型配置读取失败')
    })
    return () => controller.abort()
  }, [api, sid, setOptions])

  useEffect(() => {
    const controller = new AbortController()
    setChecked([])
    setGranted([])
    if (routing.mode === 'LOCAL_ONLY' || !model) return
    api.previewModelConsent({ model: model.id, mode: routing.mode, scopes: [] }, sid, controller.signal)
      .then(({ scopes: next }) => {
        if (!controller.signal.aborted) { setChecked(next); setGranted(next) }
      }).catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '授权读取失败')
      })
    return () => controller.abort()
  }, [api, sid, routing.mode, model, revision])

  async function run(action: () => Promise<void>) {
    setError(''); setNotice(''); setBusy(true)
    try { await action() } catch (cause) {
      setError(cause instanceof Error ? cause.message : '模型设置失败')
    } finally { setBusy(false) }
  }

  async function authorize(scope: 'once' | 'session' | 'account', revoke = false) {
    if (!model || routing.mode === 'LOCAL_ONLY') return
    const body: Consent = { model: model.id, mode: routing.mode, scopes: revoke ? [] : checked,
      target_revision: model.target_revision }
    if (!revoke && !body.scopes.includes('question')) throw new Error('必须选择当前问题')
    if (!window.confirm(revoke ? '撤销所选范围的外发授权？' :
      `允许 ${model.provider} / ${model.alias} 处理：${checked.map((item) => scopes[item]).join('、')}？`)) return
    if (scope === 'once') {
      choice({ ...routing, model: model.id }, body)
      return
    }
    await api.saveModelConsent(body, scope === 'session' ? sid : undefined)
    choice({ ...routing, model: model.id })
    refresh((value) => value + 1)
    setNotice(revoke ? '已撤销所选范围授权' : '授权已保存')
  }

  return <fieldset className="managed-routing" disabled={!loaded || pending || busy}>
    <legend>模型与外发授权</legend>
    <label>模型模式 <select value={routing.mode} onChange={(event) => {
      const mode = event.currentTarget.value as RoutingOptions['mode']
      choice({ ...defaultRouting, mode })
    }}>
      <option value="LOCAL_ONLY">仅本地</option>
      <option value="EXTERNAL_ONLY">仅线上</option>
      <option value="HYBRID_AGENT">混合智能体</option>
    </select></label>
    {external && <>
      <p>线上服务会处理你明确授权的数据。混合模式的最终回答始终由本地模型生成。</p>
      <label>外部模型 <select value={routing.model ?? ''} onChange={(event) => choice({
        ...routing, model: event.currentTarget.value || null,
      })}>
        <option value="">使用管理员设定的默认模型</option>
        {eligible.map((item) => <option key={item.id} value={item.id} disabled={!item.available}>
          {item.provider} · {item.alias}{!item.available && '（不可用）'}
        </option>)}
      </select></label>
      {routing.mode === 'HYBRID_AGENT' && <>
        <label>外部辅助 <select value={routing.assist} onChange={(event) => choice({
          ...routing, assist: event.currentTarget.value as RoutingOptions['assist'],
        })}>
          <option value="off">禁止</option><option value="auto">复杂任务自动辅助</option><option value="manual">主动请求辅助</option>
        </select></label>
        <label>辅助最长等待（秒） <input type="number" min={1} max={30} value={routing.wait_seconds}
          onChange={(event) => {
            const value = event.currentTarget.valueAsNumber
            if (value >= 1 && value <= 30) choice({ ...routing, wait_seconds: value })
          }} /></label>
      </>}
      {model ? <details>
        <summary>管理外发授权与用量</summary>
        <p>{once ? '下一次发送已授权（不会写入账户）' : '当前已授权'}：{(once ?? granted).map((scope) => scopes[scope]).join('、') || '无'}</p>
        <p>本人今日最多还可发起 {model.remaining_calls} 次（共享预算可能更早耗尽）。</p>
        <p>{model.price ? `${model.price.currency} · ${model.price.version}（按配置估算）` : '尚无配置价格'}</p>
        {model.scopes.filter((scope) => routing.mode !== 'HYBRID_AGENT' || scope !== 'persona').map((scope) =>
          <label key={scope}><input type="checkbox" checked={checked.includes(scope)}
            onChange={(event) => setChecked(event.currentTarget.checked ? [...checked, scope] : checked.filter((value) => value !== scope))} />
          {scopes[scope]}</label>,
        )}
        <button type="button" onClick={() => void run(() => authorize('once'))}>仅授权下一次</button>
        <button type="button" onClick={() => void run(() => authorize('session'))}>授权本会话</button>
        <button type="button" onClick={() => void run(() => authorize('account'))}>持续授权</button>
        <button type="button" onClick={() => void run(() => authorize('session', true))}>撤销本会话授权</button>
        <button type="button" onClick={() => void run(() => authorize('account', true))}>撤销持续授权</button>
        <button type="button" onClick={() => void run(async () => setUsage(await api.externalUsage()))}>查看最近用量</button>
        {usage.slice(0, 5).map((row) => <p key={row.trace_id}>{row.model} · {row.status} ·
          {row.total_tokens ?? '未知'} token · {row.cost_micros != null ?
            `${row.cost_micros / 1_000_000} ${row.currency}（配置费率估算）` : '费用未知'}</p>)}
      </details> : <p role="status">没有为此模式配置可选模型。</p>}
    </>}
    <button type="button" onClick={() => void run(async () => {
      await api.saveModelPreferences(sid, routing); setNotice('已保存本会话模型偏好')
    })}>保存本会话偏好</button>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </fieldset>
}
