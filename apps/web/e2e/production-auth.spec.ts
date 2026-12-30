import { expect, test, type Page } from '@playwright/test'

const e2ePassword = process.env.T09_E2E_PASSWORD
test.skip(!e2ePassword, 'Requires an explicitly supplied isolated E2E account password')

async function passwordLogin(page: Page, identifier: string, password: string) {
  await page.goto('/')
  await page.getByLabel('用户名或邮箱').fill(identifier)
  await page.getByLabel('密码').fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
}

test('production-style password login preserves admin and ordinary-user boundaries', async ({ page }) => {
  await passwordLogin(page, 't09-password-admin', e2ePassword ?? '')
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
  await expect(page.getByRole('button', { name: '管理后台' })).toBeVisible()

  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
  await expect(page.getByLabel('开发用户名')).toHaveCount(0)
  await expect(page.getByLabel('管理员开发登录')).toHaveCount(0)

  await passwordLogin(page, 't09-password-user', e2ePassword ?? '')
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
  await expect(page.getByRole('button', { name: '管理后台' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Dialogue Lab' })).toHaveCount(0)
})

test('production-style login reports a safe failure and fits at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await passwordLogin(page, 't09-password-admin', 'wrong-password')
  await expect(page.getByText('Invalid credentials')).toBeVisible()
  await expect(page.locator('input[type="password"]')).toHaveValue('')
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})