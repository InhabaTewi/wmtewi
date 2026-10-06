import { expect, test, type Page } from '@playwright/test'

async function adminLogin(page: Page) {
  await page.goto('/')
  await page.getByLabel('开发用户名').fill('t09-e2e-shared-config')
  await page.getByLabel('管理员开发登录').check()
  await page.getByRole('button', { name: '开发登录' }).click()
  await page.getByRole('button', { name: 'Dialogue Lab' }).click()
  await expect(page.getByRole('heading', { name: 'Shared Config / Model Runtime' })).toBeVisible()
}

test('administrator manages safe shared configuration and previews resolver sources', async ({ page }) => {
  const profileName = `E2E Profile ${Date.now()}`
  await adminLogin(page)
  await expect(page.getByRole('heading', { name: 'Provider Profiles', exact: true })).toBeVisible()
  await page.getByLabel('New profile name').fill(profileName)
  await page.getByRole('button', { name: 'Create profile' }).click()
  await expect(page.getByText('Profile created.')).toBeVisible()
  await page.getByLabel('Copy profile name').fill(`${profileName} Copy`)
  await page.getByRole('button', { name: 'Copy profile' }).click()
  await expect(page.getByText('Profile copied. Provider configs were copied.')).toBeVisible()
  await page.getByLabel('Profile name', { exact: true }).fill('E2E Profile Renamed')
  await page.getByRole('button', { name: 'Save profile' }).click()
  await expect(page.getByText('Profile saved.')).toBeVisible()
  await page.getByLabel('History limit').fill('14')
  await page.getByLabel('Default provider').fill('cloud')
  await page.getByLabel('Default model').fill('shared-model')
  await page.getByLabel('Provider mode').selectOption('cloud')
  await page.getByLabel('fallback_policy').fill('{"enabled":false}')
  await page.getByRole('button', { name: 'Save shared config' }).click()
  await page.getByRole('button', { name: 'Resolve config' }).click()
  await expect(page.getByText('shared config').first()).toBeVisible()
  await expect(page.getByText('Secret value editing is disabled until Secret Manager is available.').first()).toBeVisible()
  await expect(page.locator('input[aria-label="api_key"]')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Model Runtime Summary' })).toBeVisible()
})

test('ordinary user cannot open Dialogue Lab and mobile layout does not overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByLabel('开发用户名').fill('t09-e2e-shared-config-user')
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('button', { name: 'Dialogue Lab' })).toHaveCount(0)
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})