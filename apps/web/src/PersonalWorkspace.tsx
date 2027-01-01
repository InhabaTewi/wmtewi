import { useEffect, useState } from 'react'
import type {
  ApiClient, PersonalCollection, PersonalDocument, PersonalHit, PersonalMemory, PersonalMemoryPolicy,
  PersonalMemoryType, PersonalWork,
} from './api'

const policies: Record<PersonalMemoryPolicy, string> = {
  off: '暂停自动提取', review: '候选需确认', high_confidence: '允许自动保存高置信度事实', explicit: '仅处理明确记忆指令',
}
const memoryTypes: Record<PersonalMemoryType, string> = {
  stable_fact: '稳定事实', preference: '偏好', relationship: '称呼与关系',
  state_change: '状态变化', event: '事件', task: '任务',
}
const workStates: Record<string, string> = {
  pending: '待处理', running: '处理中', completed: '已完成', retry: '等待重试', failed: '永久失败', cancelled: '已取消',
}
const workKinds: Record<string, string> = {
  extract: '提取记忆', memory_vector: '记忆向量化', summary: '会话摘要',
  index_document: '索引文档', reindex_document: '重新索引',
}

export function PersonalWorkspace({ api, onAsk }: { api: ApiClient; onAsk?: (document: PersonalDocument) => void }) {
  const [memories, setMemories] = useState<PersonalMemory[]>([])
  const [collections, setCollections] = useState<PersonalCollection[]>([])
  const [documents, setDocuments] = useState<PersonalDocument[]>([])
  const [hits, setHits] = useState<PersonalHit[] | null>(null)
  const [policy, setPolicy] = useState<PersonalMemoryPolicy>('review')
  const [search, setSearch] = useState('')
  const [history, setHistory] = useState(false)
  const [newMemory, setNewMemory] = useState('')
  const [newMemoryType, setNewMemoryType] = useState<PersonalMemoryType>('stable_fact')
  const [collection, setCollection] = useState('')
  const [name, setName] = useState('')
  const [question, setQuestion] = useState('')
  const [edit, setEdit] = useState<{ id: string; content: string } | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [background, setBackground] = useState(false)
  const [work, setWork] = useState<PersonalWork[] | null>(null)

  useEffect(() => {
    let live = true
    void Promise.all([api.personalMemories('', false), api.memoryPolicy(), api.personalCollections()])
      .then(([rows, settings, groups]) => {
        if (!live) return
        setMemories(rows)
        setPolicy(settings.policy)
        setCollections(groups)
      })
      .catch(() => { if (live) setError('无法加载个人工作区') })
      .finally(() => { if (live) setBusy(false) })
    return () => { live = false }
  }, [api])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await action() }
    catch (err) { setError(err instanceof Error ? err.message : '操作失败') }
    finally { setBusy(false) }
  }

  const refreshMemories = async () => setMemories(await api.personalMemories(search, history))
  async function selectCollection(id: string) {
    const rows = id ? await api.personalDocuments(id) : []
    setCollection(id)
    setDocuments(rows)
    setHits(null)
  }
  const refreshDocuments = async () => {
    setDocuments(await api.personalDocuments(collection))
    setHits(null)
  }
  const refreshWork = async () => {
    setWork(await api.personalWork())
    await refreshMemories()
    if (collection) await refreshDocuments()
  }

  return <section className="personal-workspace" aria-label="记忆与知识库">
    <h2>记忆与知识库</h2>
    {busy && <p role="status">正在处理…</p>}
    {error && <p role="alert">{error}</p>}
    <fieldset disabled={busy}>
      <legend>我的长期记忆</legend>
      <label>自动记忆策略 <select aria-label="自动记忆策略" value={policy} onChange={(event) => {
        const next = event.currentTarget.value as PersonalMemoryPolicy
        void run(async () => setPolicy((await api.saveMemoryPolicy(next)).policy))
      }}>
        {Object.entries(policies).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <form onSubmit={(event) => {
        event.preventDefault()
        void run(async () => {
          await api.createPersonalMemory(newMemoryType, newMemory.trim())
          setNewMemory('')
          await refreshMemories()
        })
      }}>
        <label>手动添加记忆
          <textarea required maxLength={512} value={newMemory} onChange={(event) => setNewMemory(event.target.value)} />
        </label>
        <label>记忆类型
          <select aria-label="记忆类型" value={newMemoryType} onChange={(event) => {
            setNewMemoryType(event.currentTarget.value as PersonalMemoryType)
          }}>
            {Object.entries(memoryTypes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <button type="submit">添加记忆</button>
      </form>
      <form onSubmit={(event) => { event.preventDefault(); void run(refreshMemories) }}>
        <label>关键词 <input value={search} maxLength={200} onChange={(event) => setSearch(event.target.value)} /></label>
        <label><input type="checkbox" checked={history} onChange={(event) => setHistory(event.target.checked)} /> 包含历史版本</label>
        <button type="submit">搜索记忆</button>
      </form>
      {memories.length === 0 && !busy && <p>没有符合条件的记忆。</p>}
      <ul>{memories.map((memory) => <li key={memory.id}>
        <p>{memory.content}</p>
        <small>{memory.type} · v{memory.version} · {memory.valid_to ? '历史' : memory.confirmed ? '已确认' : '待确认'}</small>
        {memory.source_message_id && <details><summary>来源</summary>会话 {memory.session_id} / 消息 {memory.source_message_id}</details>}
        {!memory.valid_to && <div>
          {!memory.confirmed && <button type="button" onClick={() => void run(async () => {
            await api.confirmMemory(memory.id); await refreshMemories()
          })}>{memory.supersedes_id ? '确认并替换旧记忆' : '确认'}</button>}
          {(memory.confirmed || !memory.supersedes_id) &&
            <button type="button" onClick={() => setEdit({ id: memory.id, content: memory.content })}>纠正</button>}
          <button type="button" onClick={() => {
            if (window.confirm('遗忘这条记忆及其历史版本？原始聊天仍保留。')) void run(async () => {
              await api.forgetMemory(memory.id); await refreshMemories()
            })
          }}>{memory.confirmed ? '遗忘' : '拒绝并遗忘'}</button>
        </div>}
      </li>)}</ul>
      {edit && <form onSubmit={(event) => {
        event.preventDefault()
        void run(async () => {
          await api.correctMemory(edit.id, edit.content); setEdit(null); await refreshMemories()
        })
      }}>
        <label>纠正记忆 <textarea required maxLength={512} value={edit.content} onChange={(event) => setEdit({ ...edit, content: event.target.value })} /></label>
        <button type="submit">保存更正</button><button type="button" onClick={() => setEdit(null)}>取消</button>
      </form>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>私人知识库</legend>
      <form onSubmit={(event) => {
        event.preventDefault()
        void run(async () => {
          const created = await api.createPersonalCollection(name.trim())
          setCollections(await api.personalCollections()); setName(''); await selectCollection(created.id)
        })
      }}>
        <label>集合名称 <input required maxLength={128} value={name} onChange={(event) => setName(event.target.value)} /></label>
        <button type="submit">创建集合</button>
      </form>
      <label>当前集合 <select value={collection} onChange={(event) => {
        const id = event.currentTarget.value
        void run(() => selectCollection(id))
      }}>
        <option value="">请选择</option>
        {collections.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
      </select></label>
      {collection && <>
        <label><input type="checkbox" checked={background} onChange={(event) => setBackground(event.target.checked)} /> 后台索引</label>
        <label>上传文档（TXT / Markdown / DOCX / PDF / XLSX） <input type="file" accept=".txt,.md,.markdown,.docx,.pdf,.xlsx" onChange={(event) => {
          const file = event.currentTarget.files?.[0]
          event.currentTarget.value = ''
          if (!file) return
          void run(async () => {
            if (file.size > 2 * 1024 * 1024) throw new Error('文件不能超过 2 MiB')
            await api.uploadPersonalDocument(collection, file, background)
            await (background ? refreshWork() : refreshDocuments())
          })
        }} /></label>
        {documents.length === 0 && <p>此集合没有已索引的文档。</p>}
        <ul>{documents.map((doc) => <li key={doc.id}>
          {doc.source_uri} · v{doc.version} · 已索引{' '}
          <details>
            <summary>文档详情</summary>
            <dl><dt>文件</dt><dd>{doc.source_uri}</dd><dt>当前版本</dt><dd>v{doc.version}</dd><dt>文档 ID</dt><dd>{doc.id}</dd></dl>
            {onAsk && <button type="button" onClick={() => onAsk(doc)}>针对这一版提问</button>}
          </details>
          <button type="button" onClick={() => void run(async () => {
            await api.reindexPersonalDocument(collection, doc.id, background)
            await (background ? refreshWork() : refreshDocuments())
          })}>重新索引</button>
          <button type="button" onClick={() => {
            if (window.confirm('删除此文档的当前索引？')) void run(async () => {
              await api.deletePersonalDocument(collection, doc.id); await refreshDocuments()
            })
          }}>删除文档</button>
        </li>)}</ul>
        <form onSubmit={(event) => { event.preventDefault(); void run(async () => setHits(await api.searchPersonalDocuments(collection, question))) }}>
          <label>检索问题 <input required maxLength={384} value={question} onChange={(event) => setQuestion(event.target.value)} /></label>
          <button type="submit">检索</button>
        </form>
        {hits?.length === 0 && <p>没有找到相关片段。</p>}
        <ul>{hits?.map((hit) => <li key={hit.id}>
          <strong>{hit.source_uri} · v{hit.document_version} · 片段 {(hit.ordinal ?? 0) + 1}</strong><p>{hit.content}</p>
        </li>)}</ul>
      </>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>后台任务</legend>
      <button type="button" onClick={() => void run(refreshWork)}>刷新后台任务</button>
      {work?.length === 0 && <p>没有后台任务。</p>}
      <ul>{work?.map((job) => <li key={job.id}>
        {workKinds[job.kind] ?? job.kind} · {workStates[job.state] ?? job.state} · 尝试 {job.attempts} 次
        {job.error && <small> · {job.error}</small>}
        {job.state === 'failed' && <button type="button" onClick={() => void run(async () => {
          await api.updatePersonalWork(job.id, 'retry'); await refreshWork()
        })}>重试</button>}
        {['pending', 'running', 'retry', 'failed'].includes(job.state) &&
          <button type="button" onClick={() => void run(async () => {
            await api.updatePersonalWork(job.id, 'cancel'); await refreshWork()
          })}>取消任务</button>}
      </li>)}</ul>
    </fieldset>
  </section>
}
