import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { viewFromHash } from './App'
import { passwordValidationError, UserManagement } from './UserManagement'

describe('user management RBAC UI', () => {
  it('renders localized user-management controls without password values', () => {
    const markup = renderToStaticMarkup(<UserManagement api={{ listManagedUsers: async () => [] } as never} />)
    for (const label of ['用户管理', '创建用户', '用户列表', '用户名', '显示名', '角色', '状态', '操作', '初始密码', '确认密码']) {
      expect(markup).toContain(label)
    }
    expect(markup).toContain('type="password"')
    expect(markup).not.toContain('password_hash')
  })

  it('reports Chinese mismatch and weak-password validation errors', () => {
    expect(passwordValidationError('StrongPassword12', 'other')).toBe('两次输入的密码不一致。')
    expect(passwordValidationError('alllowercase12', 'alllowercase12')).toBe('密码至少需要 12 个字符，且包含大小写字母和数字。')
    expect(passwordValidationError('StrongPassword12', 'StrongPassword12')).toBeNull()
  })

  it('resolves direct user-management access only for the users route', () => {
    expect(viewFromHash('#/users')).toBe('users')
    expect(viewFromHash('#/chat')).toBe('chat')
    expect(viewFromHash('#/admin/r12-review')).toBe('r12-review')
    expect(viewFromHash('#/admin/desktop-agent')).toBe('desktop-agent')
  })
})