import { useEffect, useState } from 'react'
import type { ApiClient, ModelAdministration as Catalog } from './api'
import { adminCallFailureLabel } from './modelAdministrationUtils'

const providerTemplate = {
  name: '', protocol: 'compatible', endpoint: 'https://provider.example/v1', secret_ref: 'PROVIDER',
  enabled: false, internal: false, connect_timeout: 5, read_timeout: 30, max_concurrent: 2, health_retries: 0,
}
const modelTemplate = {
  provider: '', remote_model: '', alias: '', enabled: false, modes: ['EXTERNAL_ONLY', 'HYBRID_AGENT'],
  default_for: [], allowed_user_ids: [], allowed_scopes: ['question'], response_format: 'json_object', token_parameter: 'max_tokens', reasoning: 'provider_default',
  streaming: false, tools: false, vision: false, max_input_tokens: 8000, max_output_tokens: 1024,
  daily_calls: 30, user_daily_calls: 10, daily_cost_micros: null, user_daily_cost_micros: null,
  request_cost_micros: null, price: null,
}
const probeDetails: Readonly<Record<string, string>> = {
  'configured model listed; inference not verified': '已连通并找到模型；未验证生成',
  'models endpoint unsupported; inference not verified': '不支持列出模型；未验证生成',
  'configured model not listed': '服务未列出所配置的模型',
  'models response invalid': '模型列表响应格式无效',
  'authentication failed': '供应商鉴权失败',
  'not configured': '供应商未配置',
  'endpoint unavailable': '无法连接供应商',
}

export function ModelAdministration({ api }: { api: ApiClient }) {
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [kind, setKind] = useState<'providers' | 'models'>('providers')
  const [id, setId] = useState('')
  const [config, setConfig] = useState(JSON.stringify(providerTemplate, null, 2))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  useEffect(() => {
    let live = true
    api.modelAdministration().then((data) => { if (live) setCatalog(data) }).catch((cause: unknown) => {
      if (live) setError(cause instanceof Error ? cause.message : '无法读取模型配置')
    })
    return () => { live = false }
  }, [api])

  function edit(value: typeof kind, key: string, record?: Record<string, unknown>) {
    setKind(value)
    setId(key)
    setConfig(JSON.stringify(record ?? (value === 'providers' ? providerTemplate : modelTemplate), null, 2))
  }

  function budgetText(value: Record<string, number>) {
    const entries = Object.entries(value)
    return entries.length
      ? entries.map(([currency, micros]) => `${currency} ${(micros / 1_000_000).toFixed(6)}`).join(' · ')
      : '未设置'
  }

  async function run(action: () => Promise<string>) {
    setBusy(true); setError(''); setNotice('')
    try {
      setNotice(await action())
      setCatalog(await api.modelAdministration())
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '模型配置保存失败')
    } finally { setBusy(false) }
  }

  return <section className="personal-workspace">
    <h2>外部模型管理</h2>
    <p>端点必须获部署方批准。只填写 Secret 引用名，不在页面输入密钥。价格和限额以百万 token 单价、微货币单位记录。</p>
    <p>测试模型请在 allowed_user_ids 填写指定测试用户的 UUID。空数组不开放给任何用户；null 不限制用户。</p>
    {catalog && <>
      <details>
        <summary>跨模型每日预算</summary>
        <p>用户总额：{budgetText(catalog.budgets.user_daily_cost_micros)}</p>
        <p>单供应商总额：{budgetText(catalog.budgets.provider_daily_cost_micros)}</p>
        <p>系统总额：{budgetText(catalog.budgets.system_daily_cost_micros)}</p>
        <p>不同币种分别计算；无价格、未知费用或未配置币种会阻止受预算控制的调用。</p>
      </details>
      <fieldset disabled={busy}>
        <legend>供应商与模型</legend>
        <button type="button" onClick={() => edit('providers', '')}>新增供应商</button>
        <button type="button" onClick={() => edit('models', '')}>新增模型</button>
        {catalog.providers.map((row) => <p key={row.id}>
          <button type="button" onClick={() => edit('providers', row.id, row.config)}>编辑供应商 {row.id}</button>
          {' · '}{row.config.name} · {row.config.protocol} · {row.config.enabled ? '启用' : '禁用'}
          {' · 密钥'}{row.key_configured ? '已配置' : '未配置'}
          {' · '}{row.last_error ?? (row.last_success_at ? `上次探测 ${row.last_success_at}` : '未探测')}
        </p>)}
        {catalog.models.map((row) => <p key={row.id}>
          <button type="button" onClick={() => edit('models', row.id, row.config)}>编辑模型 {row.config.alias} ({row.id})</button>
          {' · 远端 ID '}{row.config.remote_model} · {row.config.modes.join('、') || '无模式'}
          {' · '}{row.config.enabled ? '启用' : '禁用'}
          {' · 价格 '}{row.config.price
            ? `${row.config.price.currency} ${row.config.price.version}`
            : '未配置'}
          {' · 限额 '}{row.config.daily_calls} 次/日，用户 {row.config.user_daily_calls} 次/日
          {row.config.daily_cost_micros != null &&
            `，模型 ${row.config.price?.currency ?? '未知币种'} ${(row.config.daily_cost_micros / 1_000_000).toFixed(6)}/日`}
          {row.config.user_daily_cost_micros != null &&
            `，用户/模型 ${row.config.price?.currency ?? '未知币种'} ${(row.config.user_daily_cost_micros / 1_000_000).toFixed(6)}/日`}
          <button type="button" onClick={() => void run(async () => {
            const probe = await api.testManagedModel(row.id)
            return `模型状态：${probeDetails[probe.detail ?? ''] ?? probe.state}`
          })}>测试连接</button>
        </p>)}
        <form onSubmit={(event) => {
          event.preventDefault()
          void run(async () => {
            const value: unknown = JSON.parse(config)
            if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Error('配置必须是 JSON 对象')
            await api.saveManagedModel(kind, id, Object.fromEntries(Object.entries(value)))
            return '配置已保存'
          })
        }}>
          <label>{kind === 'providers' ? '供应商 ID' : '模型 ID'} <input value={id} required
            pattern="[a-z][a-z0-9-]*" maxLength={63} onChange={(event) => setId(event.currentTarget.value)} /></label>
          <label>配置 JSON <textarea required rows={14} value={config} onChange={(event) => setConfig(event.currentTarget.value)} /></label>
          <button type="submit">保存配置</button>
        </form>
      </fieldset>
      <details>
        <summary>最近调用记录（{catalog.usage.length}）</summary>
        <ul>{catalog.usage.map((row) => {
          const failureLabel = adminCallFailureLabel(row.status, row.error)
          return <li key={row.trace_id}>{row.provider} / {row.model} · {row.status} ·
            {row.total_tokens ?? '未知'} token · {row.cost_micros != null ?
              `${row.cost_micros / 1_000_000} ${row.currency}（配置费率估算）` : '费用未知'}
            {failureLabel && ` · ${failureLabel}`}</li>
        })}</ul>
      </details>
    </>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </section>
}

export function ChangePassword({ api, done }: { api: ApiClient; done: () => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  return <section className="personal-workspace">
    <h2>修改自己的密码</h2>
    <p>验证当前密码。修改成功后，所有旧登录会话都将失效，请重新登录。</p>
    <form onSubmit={(event) => {
      event.preventDefault()
      setBusy(true); setError('')
      void api.changeOwnPassword(current, next).then(done).catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : '密码修改失败')
      }).finally(() => { setBusy(false); setCurrent(''); setNext('') })
    }}>
      <label>当前密码 <input required type="password" autoComplete="current-password" value={current}
        onChange={(event) => setCurrent(event.currentTarget.value)} /></label>
      <label>新密码 <input required type="password" autoComplete="new-password" minLength={12} value={next}
        onChange={(event) => setNext(event.currentTarget.value)} /></label>
      <button type="submit" disabled={busy}>修改密码</button>
    </form>
    {error && <p role="alert">{error}</p>}
  </section>
}
