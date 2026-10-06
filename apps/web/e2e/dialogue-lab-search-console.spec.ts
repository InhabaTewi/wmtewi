import { expect, test, type Page } from '@playwright/test'

async function login(page: Page, username: string, admin = false) {
  await page.goto('/')
  await page.getByLabel('开发用户名').fill(username)
  if (admin) await page.getByLabel('管理员开发登录').check()
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
}

async function openSearchConsole(page: Page) {
  await login(page, 't09-e2e-search-console', true)
  await page.getByRole('button', { name: 'Dialogue Lab' }).click()
  await expect(page.locator('.search-console')).toBeVisible()
}

test('administrator uses deterministic Search Console safe projections and dry-run', async ({ page }) => {
  await openSearchConsole(page)
  await expect(page.getByRole('region', { name: 'Search query' })).toBeVisible()
  await page.getByLabel('Search query text').fill('browser deterministic search')
  await page.getByLabel('Search mode').selectOption('quick_search')
  await page.getByRole('button', { name: 'Run search' }).click()
  await expect(page.getByText(/Fresh deterministic result|Cache hit/)).toBeVisible()
  await expect(page.getByText('Redaction applied: true')).toBeVisible()
  await page.getByRole('button', { name: /Mock search result/ }).click()
  await expect(page.getByLabel('Evidence detail')).toContainText('https://mock.search.invalid/quick_search/')
  await expect(page.getByLabel('Evidence detail')).toContainText('Safe metadata: unavailable in F-1')

  await page.getByLabel('Search query text').fill('browser official lookup')
  await page.getByLabel('Search mode').selectOption('official_lookup')
  await page.getByRole('button', { name: 'Run search' }).click()
  await expect(page.getByRole('button', { name: /Mock official reference/ })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Search cache' })).toBeVisible()
  await expect(page.getByLabel('Search sources')).toContainText('local-search-source')
  await expect(page.getByLabel('Crawl tasks')).toContainText('pending')
  await expect(page.getByRole('button', { name: 'Edit sources — planned F-3' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Edit crawl tasks — planned F-3' })).toBeDisabled()

  await page.getByRole('button', { name: 'Run due dry-run' }).click()
  await expect(page.getByText('Would run: 1')).toBeVisible()
  await expect(page.getByText('External network disabled: true')).toBeVisible()
  await expect(page.getByText('State mutated: false')).toBeVisible()
  for (const forbidden of ['local-test-only', 'SERVICE_TOKEN', 'DATABASE_URL', 'Authorization', 'OPENAI_API_KEY']) await expect(page.getByText(forbidden, { exact: false })).toHaveCount(0)
})

test('ordinary user cannot access Search Console', async ({ page }) => {
  await login(page, 't09-e2e-search-console-user')
  await expect(page.getByRole('button', { name: 'Dialogue Lab' })).toHaveCount(0)
  await expect(page.locator('.search-console')).toHaveCount(0)
})

test('Search Console has no horizontal overflow at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openSearchConsole(page)
  await expect(page.locator('.search-console')).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})