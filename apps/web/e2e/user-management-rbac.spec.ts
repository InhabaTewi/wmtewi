import { expect, test } from '@playwright/test'

const username = `test_rbac_viewer_${Date.now()}`
const password = `Rb${Date.now()}Aa9`
const e2ePassword = process.env.T09_E2E_PASSWORD
const allowUserManagement = process.env.T09_E2E_ALLOW_USER_MANAGEMENT === 'true'
test.skip(
  !e2ePassword || !allowUserManagement,
  'Requires an isolated E2E password and explicit permission to create/disable a test account',
)

async function login(page, identifier: string, secret: string) {
  await page.goto('/tewi/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  await page.getByLabel('用户名或邮箱').fill(identifier)
  await page.getByLabel('密码').fill(secret)
  await page.getByRole('button', { name: '登录', exact: true }).click()
}

test('built candidate enforces user-management RBAC without leaking credentials', async ({ page }) => {
  await login(page, 't09-password-admin', e2ePassword ?? '')
  await page.getByRole('button', { name: '用户管理' }).click()
  await expect(page.getByRole('heading', { name: '用户管理' })).toBeVisible()
  await page.getByLabel('用户名').fill(username)
  await page.getByLabel('显示名').fill('RBAC 浏览器测试用户')
  await page.getByLabel('初始密码').fill(password)
  await page.getByLabel('确认密码').fill(password)
  await page.getByRole('button', { name: '创建用户' }).click()
  await expect(page.getByText('用户已创建。请通过安全渠道告知初始密码。')).toBeVisible()
  await expect(page.locator('body')).not.toContainText(password)

  await page.getByRole('button', { name: '退出登录' }).click()
  await login(page, username, password)
  await expect(page.getByRole('button', { name: '用户管理' })).toHaveCount(0)
  await page.goto('/tewi/#/users')
  await expect(page.getByRole('heading', { name: '无权限' })).toBeVisible()
  await expect(page.getByRole('button', { name: '创建用户' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '禁用' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '重置密码' })).toHaveCount(0)

  await login(page, 't09-password-admin', e2ePassword ?? '')
  await page.getByRole('button', { name: '用户管理' }).click()
  page.once('dialog', dialog => dialog.accept())
  await page.locator('article', { hasText: username }).getByRole('button', { name: '禁用' }).click()
  await expect(page.getByText('用户已禁用，现有会话已失效。')).toBeVisible()
  await page.getByRole('button', { name: '退出登录' }).click()
  await login(page, username, password)
  await expect(page.getByText('Invalid credentials')).toBeVisible()
})

test('built candidate user management fits at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await login(page, 't09-password-admin', e2ePassword ?? '')
  await page.getByRole('button', { name: '用户管理' }).click()
  await expect(page.getByRole('heading', { name: '用户管理' })).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})