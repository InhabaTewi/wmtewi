import { expect, test, type Page } from '@playwright/test'

const ready = {
  state: 'ready', runtime_available: true, login_state: 'idle', qr_available: false, expires_at: null,
  test_send_available: false, broker_state: 'healthy', test_send_state: 'not_configured', outbound_enabled: false,
  public_exposure: false, last_error_category: null,
}
const pending = { ...ready, state: 'login_pending', login_state: 'pending', qr_available: true }

async function login(page: Page) {
  await page.goto('/')
  await page.getByLabel('开发用户名').fill('t09-e2e-qq-login')
  await page.getByLabel('管理员开发登录').check()
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
}

async function mockQQBrokerApi(page: Page) {
  let current = ready
  await page.route('**/admin/dialogue-lab/qq-login/qr', route => route.fulfill({ status: 200, contentType: 'image/png', body: Buffer.from('fake-png') }))
  await page.route('**/admin/dialogue-lab/qq-login/prepare', route => {
    current = pending
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ action: 'prepare', result: 'success', request_id: 'browser-prepare', confirmation_matched: true, status: pending }) })
  })
  await page.route('**/admin/dialogue-lab/qq-login', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(current) }))
}

test('administrator prepares QQ login with an ephemeral QR and redacted status', async ({ page }) => {
  await mockQQBrokerApi(page)
  await login(page)
  await page.getByRole('button', { name: '对话实验室' }).click()
  await expect(page.getByRole('region', { name: 'QQ 登录' })).toBeVisible()
  await expect(page.getByText('未配置', { exact: true })).toBeVisible()
  await page.getByLabel('QQ login confirmation').fill('PREPARE QQ LOGIN')
  await page.getByRole('button', { name: '准备登录' }).click()
  await expect(page.getByRole('img', { name: 'QQ 登录二维码' })).toBeVisible()
  await expect(page.getByText('pending', { exact: true })).toBeVisible()
  await expect(page.locator('body')).not.toContainText('Authorization')
})

test('QQ login panel fits at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockQQBrokerApi(page)
  await login(page)
  await page.getByRole('button', { name: '对话实验室' }).click()
  await expect(page.getByRole('region', { name: 'QQ 登录' })).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})