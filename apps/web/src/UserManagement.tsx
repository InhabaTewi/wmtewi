import { useEffect, useState } from 'react'
import type { ApiClient, ManagedUser } from './api'

const roles: ManagedUser['role'][] = ['admin', 'operator', 'editor', 'viewer']
const roleLabels: Record<ManagedUser['role'], string> = { admin: '管理员', operator: '运维操作员', editor: '配置编辑员', viewer: '只读用户' }

export function passwordValidationError(password: string, confirmation: string): string | null {
  if (password !== confirmation) return '两次输入的密码不一致。'
  if (password.length < 12 || !/[a-z]/.test(password) || !/[A-Z]/.test(password) || !/\d/.test(password)) {
    return '密码至少需要 12 个字符，且包含大小写字母和数字。'
  }
  return null
}

export function UserManagement({ api }: { api: ApiClient }) {
  const [users, setUsers] = useState<ManagedUser[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [draft, setDraft] = useState({ username: '', display_name: '', role: 'viewer' as ManagedUser['role'], password: '', confirmation: '', enabled: true })
  const load = async () => { setLoading(true); try { setUsers(await api.listManagedUsers()); setError('') } catch { setError('无法加载用户管理数据。') } finally { setLoading(false) } }
  useEffect(() => { void load() }, [])
  const create = async () => {
    const validationError = passwordValidationError(draft.password, draft.confirmation)
    if (validationError) { setError(validationError); return }
    try { await api.createManagedUser({ username: draft.username, display_name: draft.display_name, role: draft.role, initial_password: draft.password, enabled: draft.enabled }); setDraft({ username: '', display_name: '', role: 'viewer', password: '', confirmation: '', enabled: true }); setNotice('用户已创建。请通过安全渠道告知初始密码。'); await load() } catch { setError('创建用户失败。请检查用户名、角色和密码要求。') }
  }
  const role = async (user: ManagedUser, next: ManagedUser['role']) => { if (!confirm(`确认将 ${user.display_name} 的角色改为 ${roleLabels[next]}？该操作会影响权限。`)) return; try { await api.updateManagedUserRole(user.id, next); setNotice('角色已更新，原有会话已失效。'); await load() } catch { setError('修改角色失败。最后一个管理员不能降权。') } }
  const status = async (user: ManagedUser) => { const enabled = !user.enabled; if (!confirm(enabled ? `确认启用 ${user.display_name}？` : `确认禁用 ${user.display_name}？禁用后该用户将无法登录。`)) return; try { await api.updateManagedUserStatus(user.id, enabled); setNotice(enabled ? '用户已启用。' : '用户已禁用，现有会话已失效。'); await load() } catch { setError('修改用户状态失败。最后一个管理员不能禁用。') } }
  const reset = async (user: ManagedUser) => { const password = prompt(`为 ${user.display_name} 设置新密码（不会记录到日志或报告）：`); if (!password) return; const confirmation = prompt('再次输入新密码以确认：'); const validationError = passwordValidationError(password, confirmation ?? ''); if (validationError) { setError(validationError); return } if (!confirm('确认重置密码并撤销该用户现有会话？')) return; try { await api.resetManagedUserPassword(user.id, password); setNotice('密码已重置。请通过安全渠道告知用户。') } catch { setError('重置密码失败。密码至少需要 12 个字符，且包含大小写字母和数字。') } }
  return <section className="dialogue-domain user-management" aria-label="用户管理"><p className="eyebrow">系统管理</p><h2>用户管理</h2><p>初始密码不会在创建后再次显示。请通过安全渠道交给用户，不要截图或写入日志。</p>{error && <p className="error-banner" role="alert">{error}</p>}{notice && <p className="status-copy" role="status">{notice}</p>}<div className="user-create"><h3>创建用户</h3><label>用户名<input value={draft.username} onChange={event => setDraft({ ...draft, username: event.target.value })} /></label><label>显示名<input value={draft.display_name} onChange={event => setDraft({ ...draft, display_name: event.target.value })} /></label><label>角色<select value={draft.role} onChange={event => setDraft({ ...draft, role: event.target.value as ManagedUser['role'] })}>{roles.map(item => <option value={item} key={item}>{roleLabels[item]}</option>)}</select></label><label>初始密码<input type="password" value={draft.password} onChange={event => setDraft({ ...draft, password: event.target.value })} /></label><label>确认密码<input type="password" value={draft.confirmation} onChange={event => setDraft({ ...draft, confirmation: event.target.value })} /></label><label><input type="checkbox" checked={draft.enabled} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} /> 创建后启用</label><button type="button" onClick={() => void create()}>创建用户</button></div><div className="user-list"><h3>用户列表</h3><div className="user-list-head"><span>用户名</span><span>显示名</span><span>角色</span><span>状态</span><span>操作</span></div>{loading && <p className="status-copy">正在加载用户列表...</p>}{!loading && users.length === 0 && <p className="status-copy">暂无用户。</p>}{users.map(user => <article key={user.id}><strong>{user.username || '未设置用户名'}</strong><span>{user.display_name}</span><span>{roleLabels[user.role]}</span><span>{user.enabled ? '已启用' : '已禁用'}</span><select aria-label={`${user.display_name} 的角色`} value={user.role} onChange={event => void role(user, event.target.value as ManagedUser['role'])}>{roles.map(item => <option value={item} key={item}>{roleLabels[item]}</option>)}</select><button type="button" onClick={() => void status(user)}>{user.enabled ? '禁用' : '启用'}</button><button type="button" onClick={() => void reset(user)}>重置密码</button></article>)}</div></section>
}