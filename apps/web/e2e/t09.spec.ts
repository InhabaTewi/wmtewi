import { expect, test, type Page } from '@playwright/test'

async function devLogin(page: Page, username: string, admin = false) {
  await page.goto('/')
  await page.getByLabel('开发用户名').fill(username)
  if (admin) {
    await page.getByLabel('管理员开发登录').check()
  }
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
}

test('web chat persists deterministic history after reload', async ({ page }) => {
  await devLogin(page, 't09-e2e-chat')
  await page.getByRole('button', { name: '新建会话' }).click()
  await page.getByLabel('消息内容').fill('T09 browser message')
  await page.getByRole('button', { name: '发送' }).click()
  await expect(page.getByText('T09 deterministic assistant reply.')).toBeVisible()

  await page.reload()
  await expect(page.locator('.message-list').getByText('T09 browser message')).toBeVisible()
  await expect(page.locator('.message-list').getByText('T09 deterministic assistant reply.')).toBeVisible()
})

test('administrator can view read-only dashboard sections', async ({ page }) => {
  await devLogin(page, 't09-e2e-admin', true)
  await page.getByRole('button', { name: '管理后台' }).click()

  await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible()
  for (const heading of ['Provider', '队列与 Worker', 'Workers', 'Knowledge', 'Memory', 'Persona', '最近会话', '最近 Trace']) {
    await expect(page.getByRole('heading', { name: heading })).toBeVisible()
  }
})

test('administrator can inspect Dialogue Lab capabilities and send a safe debug chat', async ({ page }) => {
  await devLogin(page, 't09-e2e-dialogue-lab', true)
  await page.getByRole('button', { name: 'Dialogue Lab' }).click()

  await expect(page.getByRole('heading', { name: 'Dialogue Lab' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Character / Persona Library' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '能力覆盖总览' })).toBeVisible()
  for (const heading of ['Character / Persona', 'Model Runtime', 'Memory', 'Knowledge', 'Debug Chat', 'QQ Channel', 'Trace / Observability']) {
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible()
  }
  await expect(page.getByRole('button', { name: /Memory deletion — planned in T09-11D/ })).toBeDisabled()
  await page.getByLabel('Debug message').fill('T09 dialogue debug message')
  await page.getByRole('button', { name: '发送 Debug Chat' }).click()
  await expect(page.getByText('T09 deterministic assistant reply.')).toBeVisible()
  await expect(page.getByText(/final provider:/)).toBeVisible()
  await expect(page.getByText(/timing: protected trace timing unavailable/)).toBeVisible()
  await expect(page.getByText(/system_prompt/i)).toHaveCount(0)
})

test('ordinary user has no administrator navigation entry', async ({ page }) => {
  await devLogin(page, 't09-e2e-user')
  await expect(page.getByRole('button', { name: '管理后台' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Dialogue Lab' })).toHaveCount(0)
})

test('Dialogue Lab has no horizontal overflow at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await devLogin(page, 't09-e2e-dialogue-mobile', true)
  await page.getByRole('button', { name: 'Dialogue Lab' }).click()
  await expect(page.getByRole('heading', { name: 'Dialogue Lab' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Character / Persona Library' })).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})