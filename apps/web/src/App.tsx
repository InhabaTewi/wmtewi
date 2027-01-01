import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { ApiClient, ApiError, type ChatMessage, type ChatModelOptions, type ChatSession, type PersonalDocument, type User } from './api'
import { AdminView } from './AdminView'
import { ChatRuntimeControls, MessageSpeech } from './ChatRuntime'
import { useChatRuntime } from './useChatRuntime'
import { DesktopAgentView } from './DesktopAgentView'
import { DialogueLabView } from './DialogueLabView'
import { LocalModelConsole } from './LocalModelConsole'
import { R12ReviewView } from './R12ReviewView'
import { UserManagement } from './UserManagement'
import { PersonalWorkspace } from './PersonalWorkspace'
import { ChangePassword, ModelAdministration } from './ModelAdministration'
import { ManagedRouting } from './ManagedRouting'
import './App.css'

const TOKEN_STORAGE_KEY = 'inaba.web.access_token'
const devLoginAvailable = import.meta.env.DEV && import.meta.env.VITE_ENABLE_DEV_LOGIN !== 'false'
type AppView = 'chat' | 'dialogue-lab' | 'admin' | 'local-model' | 'r12-review' | 'users' | 'desktop-agent' | 'personal' | 'external-models' | 'password'

export function viewFromHash(hash = window.location.hash): AppView {
  if (hash === '#/personal') return 'personal'
  if (hash === '#/password') return 'password'
  if (hash === '#/admin/external-models') return 'external-models'
  return hash === '#/users' ? 'users' : hash.startsWith('#/admin/local-model') ? 'local-model' : hash.startsWith('#/admin/r12-review') ? 'r12-review' : hash.startsWith('#/admin/desktop-agent') ? 'desktop-agent' : hash.startsWith('#/dialogue-lab') ? 'dialogue-lab' : 'chat'
}

function SourcePreview({ api, id }: { api: ApiClient; id: string }) {
  const [excerpt, setExcerpt] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(false)
  async function show() {
    setError(false)
    setLoading(true)
    try { setExcerpt((await api.knowledgeSource(id)).content) }
    catch { setError(true) }
    finally { setLoading(false) }
  }
  if (excerpt !== null) return <blockquote>{excerpt}</blockquote>
  return <>
    <button type="button" disabled={loading} onClick={() => void show()}>查看原文片段</button>
    {error && <small role="status">当前无法查看此版本的片段。</small>}
  </>
}

function App() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_STORAGE_KEY))
  const [user, setUser] = useState<User | null>(null)
  const [sessions, setSessions] = useState<ChatSession[]>([])
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [activeView, setActiveView] = useState<AppView>(viewFromHash)
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [username, setUsername] = useState('web-dev-user')
  const [adminLogin, setAdminLogin] = useState(false)
  const [loginLoading, setLoginLoading] = useState(false)
  const [sessionsLoading, setSessionsLoading] = useState(false)
  const [messagesLoading, setMessagesLoading] = useState(false)
  const [sending, setSending] = useState(false)
  const [draft, setDraft] = useState('')
  const [requireKnowledgeSources, setRequireKnowledgeSources] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [managed, setManaged] = useState<{ sid: string; options: ChatModelOptions } | null>(null)
  const [document, setDocument] = useState<{ sid: string; item: PersonalDocument } | null>(null)

  const currentSession = useRef<string | null>(null)
  const sendController = useRef<AbortController | null>(null)
  const activeGenerationId = useRef<string | null>(null)
  const selectSession = (id: string) => {
    if (selectedSessionId === id) return
    setSelectedSessionId(id)
    setMessages([])
    setManaged(null)
    setDraft('')
  }

  const handleUnauthorized = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY)
    setToken(null)
    setUser(null)
    setSessions([])
    setSelectedSessionId(null)
    setMessages([])
    setManaged(null)
    setDocument(null)
    setActiveView('chat')
  }, [])

  const api = useMemo(() => new ApiClient(() => token, handleUnauthorized), [token, handleUnauthorized])
  const chat = useChatRuntime(api, !!token && !!user && activeView === 'chat', selectedSessionId, sending)
  const managedEnabled = chat?.runtime.managed_models === true
  const managedOptions = managed?.sid === selectedSessionId ? managed?.options : undefined
  const selectedDocument = document?.sid === selectedSessionId ? document?.item : undefined
  const setManagedOptions = useCallback((options: ChatModelOptions) => {
    if (selectedSessionId) setManaged({ sid: selectedSessionId, options })
  }, [selectedSessionId])
  const sendDisabled = sending || !draft.trim() || (managedEnabled ? !managedOptions : !!(chat && !chat.options.model_mode))

  const openView = (view: AppView) => {
    if (view === 'personal') {
      window.location.hash = '/personal'
    } else if (view === 'password') {
      window.location.hash = '/password'
    } else if (view === 'external-models') {
      window.location.hash = '/admin/external-models'
    } else if (view === 'users') {
      window.location.hash = '/users'
    } else if (view === 'local-model') {
      window.location.hash = '/admin/local-model'
    } else if (view === 'r12-review') {
      window.location.hash = '/admin/r12-review'
    } else if (view === 'dialogue-lab') {
      window.location.hash = '/dialogue-lab'
    } else if (view === 'desktop-agent') {
      window.location.hash = '/admin/desktop-agent'
    } else if (window.location.hash) {
      window.history.replaceState(null, '', window.location.pathname)
    }
    setActiveView(view)
  }

  useEffect(() => {
    const syncViewFromHash = () => setActiveView(viewFromHash())
    window.addEventListener('hashchange', syncViewFromHash)
    return () => window.removeEventListener('hashchange', syncViewFromHash)
  }, [])

  useEffect(() => {
    if (!token) {
      return
    }
    let cancelled = false
    const bootstrap = async () => {
      const bootstrapApi = new ApiClient(() => token, handleUnauthorized)
      try {
        const [currentUser, userSessions] = await Promise.all([bootstrapApi.getCurrentUser(), bootstrapApi.listSessions()])
        if (cancelled) {
          return
        }
        setUser(currentUser)
        setSessions(userSessions)
        setSelectedSessionId((current) => current ?? userSessions[0]?.id ?? null)
      } catch (requestError) {
        if (!cancelled) {
          setError(formatError(requestError))
        }
      }
    }
    void bootstrap()
    return () => {
      cancelled = true
    }
  }, [token, handleUnauthorized])

  useEffect(() => {
    currentSession.current = selectedSessionId
    if (!selectedSessionId || !token) {
      return
    }
    let cancelled = false
    const loadMessages = async () => {
      const messagesApi = new ApiClient(() => token, handleUnauthorized)
      setMessagesLoading(true)
      setError(null)
      try {
        const history = await messagesApi.listMessages(selectedSessionId)
        if (!cancelled) {
          setMessages(history)
        }
      } catch (requestError) {
        if (!cancelled) {
          if (requestError instanceof ApiError && (requestError.status === 403 || requestError.status === 404)) {
            setError('会话不可用，已刷新会话列表')
            setSelectedSessionId(null)
            try {
              setSessions(await messagesApi.listSessions())
            } catch (refreshError) {
              setError(formatError(refreshError))
            }
          } else {
            setError(formatError(requestError))
          }
        }
      } finally {
        if (!cancelled) {
          setMessagesLoading(false)
        }
      }
    }
    void loadMessages()
    return () => {
      cancelled = true
    }
  }, [selectedSessionId, token, handleUnauthorized])

  const refreshSessions = async () => {
    setSessionsLoading(true)
    try {
      const userSessions = await api.listSessions()
      setSessions(userSessions)
      return userSessions
    } finally {
      setSessionsLoading(false)
    }
  }

  const handleLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const normalizedIdentifier = (devLoginAvailable ? username : identifier).trim()
    if (!normalizedIdentifier || (!devLoginAvailable && !password)) {
      setError(devLoginAvailable ? '请输入开发用户名' : '请输入用户名或邮箱和密码')
      return
    }
    setLoginLoading(true)
    setError(null)
    try {
      const result = devLoginAvailable
        ? await api.devLogin(normalizedIdentifier, undefined, adminLogin)
        : await api.login({ identifier: normalizedIdentifier, password })
      localStorage.setItem(TOKEN_STORAGE_KEY, result.access_token)
      setToken(result.access_token)
      setUser(result.user)
    } catch (requestError) {
      setError(formatError(requestError))
    } finally {
      setPassword('')
      setLoginLoading(false)
    }
  }

  const handleCreateSession = async () => {
    setError(null)
    try {
      const created = await api.createSession()
      setSessions((current) => [created, ...current])
      selectSession(created.id)
    } catch (requestError) {
      setError(formatError(requestError))
    }
  }

  const askAboutDocument = async (item: PersonalDocument) => {
    setError(null)
    try {
      const created = await api.createSession()
      setSessions((current) => [created, ...current])
      selectSession(created.id)
      setDocument({ sid: created.id, item })
      openView('chat')
    } catch (cause) {
      setError(formatError(cause))
    }
  }

  const handleStopGeneration = async () => {
    const sessionId = selectedSessionId
    const generationId = activeGenerationId.current
    sendController.current?.abort()
    if (!sessionId || !generationId) {
      return
    }
    try {
      await api.cancelGeneration(sessionId, generationId)
    } catch (requestError) {
      if (currentSession.current === sessionId) setError(formatError(requestError))
    }
  }

  const handleSendMessage = async () => {
    const content = draft.trim()
    if (!selectedSessionId || sendDisabled) {
      return
    }
    const generationId = crypto.randomUUID()
    activeGenerationId.current = generationId
    const controller = new AbortController()
    sendController.current = controller
    setSending(true)
    setError(null)
    if (managedOptions?.consent_once) {
      setManagedOptions({ ...managedOptions, consent_once: undefined, consent_revision: undefined })
    }
    try {
      const result = await api.sendMessage(
        selectedSessionId, content, managedEnabled ? managedOptions : chat?.options, controller.signal,
        generationId, requireKnowledgeSources, selectedDocument?.id,
      )
      if (currentSession.current !== selectedSessionId) return
      setDraft('')
      setMessages((current) => [...current, result.user_message, result.assistant_message])
      const updatedSessions = await refreshSessions()
      setSessions(updatedSessions)
    } catch (requestError) {
      if (!controller.signal.aborted && currentSession.current === selectedSessionId) {
        if (managedEnabled || selectedDocument) setError(formatError(requestError))
        else await handleSessionError(requestError)
      }
    } finally {
      if (sendController.current === controller) sendController.current = null
      activeGenerationId.current = null
      setSending(false)
    }
  }

  const handleDraftKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void handleSendMessage()
    }
  }

  const handleSessionError = async (requestError: unknown) => {
    if (requestError instanceof ApiError && (requestError.status === 403 || requestError.status === 404)) {
      setError('会话不可用，已刷新会话列表')
      setSelectedSessionId(null)
      try {
        await refreshSessions()
      } catch (refreshError) {
        setError(formatError(refreshError))
      }
      return
    }
    setError(formatError(requestError))
  }

  const handleLogout = async () => {
    try {
      await api.logout()
    } catch {
      // Local cleanup is sufficient when the auth session has already expired.
    } finally {
      handleUnauthorized()
    }
  }

  if (!token || !user) {
    if (
      import.meta.env.DEV
      && import.meta.env.VITE_DESKTOP_AGENT_TEST_VIEW === 'true'
      && window.location.hash === '#/desktop-agent-test'
    ) {
      return <main className="desktop-agent-test-shell"><DesktopAgentView /></main>
    }
    return (
      <main className="login-page">
        <form className="login-panel" onSubmit={handleLogin}>
          <p className="eyebrow">Inaba AI</p>
          <h1>{devLoginAvailable ? '开发登录' : '登录'}</h1>
          {devLoginAvailable ? <>
            <p className="login-copy">仅用于已启用 ENABLE_DEV_AUTH 的本地开发环境。</p>
            <label htmlFor="username">开发用户名</label>
            <input
              id="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              maxLength={128}
              required
            />
            <label className="admin-login-option">
              <input type="checkbox" checked={adminLogin} onChange={(event) => setAdminLogin(event.target.checked)} />
              管理员开发登录
            </label>
          </> : <>
            <p className="login-copy">使用已获批准的用户名或邮箱登录。</p>
            <label htmlFor="identifier">用户名或邮箱</label>
            <input id="identifier" value={identifier} onChange={(event) => setIdentifier(event.target.value)} autoComplete="username" maxLength={320} required />
            <label htmlFor="password">密码</label>
            <input id="password" type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" minLength={8} maxLength={1024} required />
          </>}
          {error && <p className="error-banner" role="alert">{error}</p>}
          <button type="submit" disabled={loginLoading}>
            {loginLoading ? '登录中...' : devLoginAvailable ? '开发登录' : '登录'}
          </button>
        </form>
      </main>
    )
  }

  return (
    <main className="app-shell">
      <aside className="session-sidebar">
        <div className="brand-block">
          <p className="eyebrow">Inaba AI</p>
          <h1>对话</h1>
          <button type="button" className="new-session-button" onClick={() => void handleCreateSession()}>
            新建会话
          </button>
        </div>
        <nav className="session-list" aria-label="会话列表">
          {sessionsLoading && <p className="status-copy">正在刷新会话...</p>}
          {!sessionsLoading && sessions.length === 0 && <p className="status-copy">还没有会话。</p>}
          {sessions.map((session) => (
            <button
              type="button"
              className={session.id === selectedSessionId ? 'session-item active' : 'session-item'}
              key={session.id}
              onClick={() => selectSession(session.id)}
            >
              <span>{session.title || '新会话'}</span>
              <time dateTime={session.updated_at}>{formatTimestamp(session.updated_at)}</time>
            </button>
          ))}
        </nav>
      </aside>
      <section className="chat-section">
        <header className="app-header">
          <div>
            <strong>{user.display_name}</strong>
            <span className="user-id">{user.id}</span>
          </div>
          <div className="header-actions">
            <nav className="app-nav" aria-label="应用导航">
              <button type="button" className={activeView === 'chat' ? 'nav-button active' : 'nav-button'} onClick={() => openView('chat')}>聊天</button>
              <button type="button" className={activeView === 'personal' ? 'nav-button active' : 'nav-button'} onClick={() => openView('personal')}>记忆与知识库</button>
              {user.auth_type === 'password' && <button type="button" className="nav-button" onClick={() => openView('password')}>修改密码</button>}
              {user.is_admin && <button type="button" className={activeView === 'dialogue-lab' ? 'nav-button active' : 'nav-button'} onClick={() => openView('dialogue-lab')}>对话实验室</button>}
              {user.is_admin && <button type="button" className={activeView === 'local-model' ? 'nav-button active' : 'nav-button'} onClick={() => openView('local-model')}>本地模型</button>}
              {user.is_admin && <button type="button" className="nav-button" onClick={() => openView('external-models')}>外部模型管理</button>}
              {user.is_admin && <button type="button" className={activeView === 'admin' ? 'nav-button active' : 'nav-button'} onClick={() => openView('admin')}>管理后台</button>}
              {user.is_admin && <button type="button" className={activeView === 'r12-review' ? 'nav-button active' : 'nav-button'} onClick={() => openView('r12-review')}>四候选审核</button>}
              {user.is_admin && <button type="button" className={activeView === 'desktop-agent' ? 'nav-button active' : 'nav-button'} onClick={() => openView('desktop-agent')}>桌面 Agent</button>}
              {user.role === 'admin' && <button type="button" className={activeView === 'users' ? 'nav-button active' : 'nav-button'} onClick={() => openView('users')}>用户管理</button>}
            </nav>
            <button type="button" className="logout-button" onClick={() => void handleLogout()}>
              退出登录
            </button>
          </div>
        </header>
        {error && <p className="error-banner" role="alert">{error}</p>}
        {activeView === 'password' ? <ChangePassword api={api} done={handleUnauthorized} />
          : activeView === 'external-models' ? (user.is_admin ? <ModelAdministration api={api} /> :
            <section className="empty-chat no-permission"><h2>无权限</h2></section>)
          : activeView === 'personal' ? <PersonalWorkspace api={api} onAsk={(item) => void askAboutDocument(item)} /> : activeView === 'desktop-agent' && !user.is_admin ? <section className="empty-chat no-permission" aria-label="无权限"><h2>无权限</h2><p>当前账户没有访问桌面 Agent 的权限。</p><button type="button" onClick={() => openView('chat')}>返回聊天</button></section> : activeView === 'desktop-agent' ? <DesktopAgentView /> : activeView === 'users' && user.role !== 'admin' ? <section className="empty-chat no-permission" aria-label="无权限"><h2>无权限</h2><p>当前账户没有访问用户管理的权限。</p><button type="button" onClick={() => openView('chat')}>返回聊天</button></section> : activeView === 'users' ? <UserManagement api={api} /> : activeView === 'r12-review' && user.is_admin ? <R12ReviewView api={api} userId={user.id} /> : activeView === 'admin' && user.is_admin ? <AdminView api={api} /> : activeView === 'dialogue-lab' && user.is_admin ? <DialogueLabView api={api} /> : activeView === 'local-model' && user.is_admin ? <LocalModelConsole api={api} /> : !selectedSessionId ? (
          <div className="empty-chat">
            <h2>选择或新建会话</h2>
            <p>会话和消息仅对当前用户可见。</p>
          </div>
        ) : (
          <>
            <div className="message-list" aria-live="polite">
              {messagesLoading && <p className="status-copy">正在加载消息...</p>}
              {!messagesLoading && messages.length === 0 && <p className="status-copy">发送第一条消息，开始对话。</p>}
              {messages.map((message) => (
                <article className={`message ${message.role === 'user' ? 'user-message' : 'assistant-message'}`} key={message.id}>
                  <p className="message-role">{message.role === 'user' ? '你' : '因幡未梦'}</p>
                  <p className="message-content">{message.content}</p>
                  {message.inference && <details>
                    <summary>模型与上下文</summary>
                    <p>最终模型：{message.inference.final_model ?? message.inference.provider ?? '未记录'}</p>
                    {message.inference.model_mode === 'EXTERNAL_ONLY'
                      ? <p>由外部模型处理本次请求。</p>
                      : <p>外部辅助：{message.inference.external_analysis === true ? `已使用 ${message.inference.external_model ?? ''}` : '未使用'}</p>}
                    <p>记忆 {message.inference.memory_injected_count ?? 0} 条 · 知识片段 {message.inference.knowledge_injected_count ?? 0} 条</p>
                    {message.inference.external_degraded === true && <p>{
                      message.inference.routing_reason === 'local_context_budget'
                        ? '外部辅助已调用，但本地上下文没有足够空间，未采用其结果。'
                        : '外部辅助不可用或未授权，已仅用本地模型。'
                    }</p>}
                    {!!message.inference.knowledge_unavailable && <p>语义检索不可用，已降级。</p>}
                    {message.inference.external_numeric_disagreement === true && <p>参考分析与回答中的数字可能不一致，请核对。</p>}
                  </details>}
                  {!!message.knowledge_sources?.length && (
                    <details className="message-sources">
                      <summary>检索参考</summary>
                      <ul>{message.knowledge_sources.map((source) => (
                        <li key={source.id}>
                          {source.source_uri ?? '未命名来源'} · v{source.document_version ?? '–'} · 片段 {(source.ordinal ?? 0) + 1}
                          <SourcePreview api={api} id={source.id} />
                        </li>
                      ))}</ul>
                    </details>
                  )}
                  {chat && message.role === 'assistant' && <MessageSpeech chat={chat} messageId={message.id} />}
                </article>
              ))}
            </div>
            <div className="composer">
              {chat && <ChatRuntimeControls chat={chat} sending={sending} />}
              {managedEnabled && <ManagedRouting key={selectedSessionId} api={api} sid={selectedSessionId}
                pending={sending} once={managedOptions?.consent_once} setOptions={setManagedOptions} />}
              {selectedDocument && <p>限定文档：{selectedDocument.source_uri} · v{selectedDocument.version}
                <button type="button" disabled={sending} onClick={() => setDocument(null)}>清除文档限定</button>
              </p>}
              <label>
                <input type="checkbox" checked={requireKnowledgeSources} disabled={sending}
                  onChange={(event) => setRequireKnowledgeSources(event.currentTarget.checked)} />
                仅在找到资料时回答
              </label>
              <textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleDraftKeyDown}
                placeholder="输入消息"
                maxLength={8000}
                disabled={sending}
                aria-label="消息内容"
              />
              <div className="composer-actions">
                <span>Enter 发送，Shift+Enter 换行</span>
                {sending ? (
                  <button type="button" className="stop-button" onClick={() => void handleStopGeneration()}>
                    停止生成
                  </button>
                ) : (
                  <button type="button" onClick={() => void handleSendMessage()} disabled={sendDisabled}>
                    发送
                  </button>
                )}
              </div>
            </div>
          </>
        )}
      </section>
    </main>
  )
}

function formatTimestamp(value: string): string {
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}

function formatError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0) {
      return '连接失败：无法访问对话服务。请确认后端 Core 已启动、网络可达，且跨域(CORS)已允许当前站点。'
    }
    if (error.status >= 500) {
      return `服务器错误：${error.message}`
    }
    return error.message
  }
  return '请求未完成，请稍后重试。'
}

export default App
