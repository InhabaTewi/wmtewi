import { expect, test, type Page } from '@playwright/test'

async function login(page: Page, username: string, admin = false) {
  await page.goto('/')
  await page.getByLabel('开发用户名').fill(username)
  if (admin) await page.getByLabel('管理员开发登录').check()
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
}

async function openDialogueDebug(page: Page) {
  await login(page, 't09-e2e-dialogue-debug', true)
  await page.getByRole('button', { name: 'Dialogue Lab' }).click()
  await expect(page.locator('.dialogue-debug-panel')).toBeVisible()
}

test('administrator creates, switches, clears, and sends a redacted debug session', async ({ page }) => {
  await openDialogueDebug(page)
  await expect(page.getByLabel('Debug session list')).toBeVisible()
  await page.getByRole('button', { name: 'Create debug session' }).click()
  await expect(page.getByLabel('Debug session detail')).toBeVisible()
  await page.getByLabel('Switch debug session card').selectOption('t09-debug-card')
  await page.getByRole('button', { name: 'Switch card' }).click()
  await expect(page.getByText('Selected debug session card updated.')).toBeVisible()

  const clearInput = page.getByLabel('Debug clear confirmation')
  await clearInput.fill('WRONG')
  await expect(page.getByRole('button', { name: 'Clear debug session' })).toBeDisabled()
  await clearInput.fill('CLEAR_DEBUG_SESSION')
  await expect(page.getByRole('button', { name: 'Clear debug session' })).toBeEnabled()

  await page.getByLabel('Debug message').fill('Browser deterministic debug request')
  await page.getByLabel('Provider override').fill('external-openai')
  await page.getByLabel('Model override').fill('t09-debug-override-model')
  await page.getByLabel('Include raw debug summary').check()
  await page.getByRole('button', { name: 'Send debug message' }).click()

  await expect(page.getByText('T09 deterministic assistant reply.')).toBeVisible()
  await expect(page.getByText('Trace ID')).toBeVisible()
  await expect(page.getByText('Final provider')).toBeVisible()
  await expect(page.locator('.debug-result').getByRole('heading', { name: 'Timing', exact: true })).toBeVisible()
  await expect(page.locator('.debug-result').getByRole('region', { name: 'Context summary' })).toBeVisible()
  await page.locator('.debug-result').getByRole('group', { name: 'Raw Debug Summary' }).click()
  await expect(page.getByText('Redacted debug summary only.')).toBeVisible()
  for (const forbidden of ['Respond using the deterministic local test provider.', 'local-test-only', 'SERVICE_TOKEN', 'DATABASE_URL', 'Authorization']) {
    await expect(page.getByText(forbidden, { exact: false })).toHaveCount(0)
  }
})

test('ordinary user cannot access Dialogue Debug', async ({ page }) => {
  await login(page, 't09-e2e-dialogue-debug-user')
  await expect(page.getByRole('button', { name: 'Dialogue Lab' })).toHaveCount(0)
})

test('Dialogue Debug has no horizontal overflow at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openDialogueDebug(page)
  await expect(page.locator('.dialogue-debug-panel')).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})