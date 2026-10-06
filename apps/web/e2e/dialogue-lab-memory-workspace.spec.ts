import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'

async function login(page: Page, username: string, admin = false) {
  await page.goto('/')
  await page.getByLabel('开发用户名').fill(username)
  if (admin) await page.getByLabel('管理员开发登录').check()
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
}

async function openWorkspace(page: Page) {
  await login(page, 't09-e2e-memory-workspace', true)
  await page.getByRole('button', { name: 'Dialogue Lab' }).click()
  await expect(page.getByRole('heading', { name: 'Memory Workspace', exact: true })).toBeVisible()
}

test('administrator filters, sorts, selects, and safely exports Memory Workspace records', async ({ page }) => {
  await openWorkspace(page)
  await expect(page.getByText('Local deterministic memory preview').first()).toBeVisible()
  await page.getByLabel('Memory semantic type').selectOption('preference')
  await page.getByLabel('Memory keyword').fill('Local deterministic')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.getByLabel('Active memory filters').getByRole('button', { name: /semantic type: preference/ })).toBeVisible()
  await page.getByLabel('Active memory filters').getByRole('button', { name: /keyword: Local deterministic/ }).click()
  await expect(page.getByLabel('Active memory filters').getByRole('button', { name: /keyword:/ })).toHaveCount(0)
  await page.getByRole('button', { name: 'Reset filters' }).click()
  await page.getByLabel('Memory sort field').selectOption('semantic_type')
  await page.getByRole('button', { name: 'Sort descending' }).click()
  await expect(page.getByRole('button', { name: 'Sort ascending' })).toBeVisible()
  await page.getByLabel('Memory page size').selectOption('10')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.getByRole('button', { name: 'Next page' })).toBeDisabled()

  await page.getByRole('checkbox', { name: /Select memory record/ }).first().check()
  await expect(page.getByText('1 selected')).toBeVisible()
  await page.getByRole('button', { name: 'Select current page' }).click()
  await page.getByRole('button', { name: 'Clear selection' }).click()
  await expect(page.getByText('0 selected')).toBeVisible()
  await page.getByRole('checkbox', { name: /Select memory record/ }).first().check()

  const currentDownload = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Export current view JSON' }).click()])
  const currentExport = JSON.parse(await readFile(await currentDownload[0].path() as string, 'utf8'))
  expect(currentExport).toMatchObject({ export_type: 'memory_workspace_current_view', view: 'atoms', redacted: true, safe_projection: true })
  expect(JSON.stringify(currentExport)).not.toContain('system_prompt')
  const selectedDownload = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Export selected JSON' }).click()])
  const selectedExport = JSON.parse(await readFile(await selectedDownload[0].path() as string, 'utf8'))
  expect(selectedExport).toMatchObject({ export_type: 'memory_workspace_selected', count: 1, redacted: true, safe_projection: true })

  for (const [tab, empty] of [['Timeline', 'No timeline events match the current filters.'], ['Relationships', 'No relationship edges match the current filters.'], ['Raw Turns', 'No raw turns match the current filters.'], ['Training Examples', 'No training examples match the current filters.']] as const) {
    await page.getByLabel('Memory keyword').fill('t09-e2e-no-memory-match')
    await page.getByRole('button', { name: 'Apply filters' }).click()
    await page.getByRole('tab', { name: tab }).click()
    await expect(page.getByText(empty)).toBeVisible()
  }

  for (const label of ['Edit JSON — T09-11D-4', 'Delete item — T09-11D-5', 'Clear range — T09-11D-5', 'Bulk delete — T09-11D-5']) await expect(page.getByRole('button', { name: label })).toBeDisabled()
  await expect(page.getByText(/system_prompt/i)).toHaveCount(0)
})

test('administrator safely edits an atom and sees revision, audit, and unsupported timeline state', async ({ page }) => {
  await openWorkspace(page)
  await page.getByText('Local deterministic memory preview').first().click()
  await page.getByRole('button', { name: 'Edit JSON', exact: true }).click()
  await expect(page.getByText(/Allowed fields: semantic_type, content, importance, confidence/)).toBeVisible()
  await expect(page.getByText(/Record hash:/)).toBeVisible()

  const editor = page.getByLabel('Memory edit JSON')
  await editor.fill(JSON.stringify({ content: 'D4B safe edited memory', importance: 0.7 }))
  await page.getByLabel('Memory edit confirmation').fill('WRONG')
  await expect(page.getByRole('button', { name: 'Save atom edit' })).toBeDisabled()
  await page.getByLabel('Memory edit confirmation').fill('EDIT_MEMORY_RECORD')
  await page.getByLabel('Memory edit reason').fill('D4B browser coverage')
  await page.getByRole('button', { name: 'Save atom edit' }).click()
  await expect(page.getByText('Memory record saved safely.')).toBeVisible()
  await expect(page.getByText('D4B safe edited memory', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Revisions', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Audit events', exact: true })).toBeVisible()
  await expect(page.getByText('D4B browser coverage')).toHaveCount(2)

  await page.getByRole('tab', { name: 'Timeline' }).click()
  await page.getByRole('button', { name: /memory_atom/ }).first().click()
  await expect(page.getByText('Safe edit is not enabled for this view')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Edit JSON', exact: true })).toBeDisabled()
  await expect(page.getByText(/system_prompt/i)).toHaveCount(0)
})

test('administrator previews and soft-deletes an atom while clear execution remains disabled', async ({ page }) => {
  await openWorkspace(page)
  await page.getByRole('tab', { name: 'Relationships' }).click()
  await page.getByRole('button', { name: /supports/ }).click()
  await expect(page.getByText('Delete is not enabled for this view')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete unsupported' })).toBeDisabled()

  await page.getByRole('tab', { name: 'Memory Atoms' }).click()
  await page.locator('.memory-assets').getByRole('button').first().click()
  await expect(page.getByRole('button', { name: 'Load delete schema' })).toBeVisible()
  await page.getByRole('button', { name: 'Preview clear range' }).click()
  await expect(page.getByText(/Matched atoms:/)).toBeVisible()
  await expect(page.getByText('CLEAR_MEMORY_RANGE')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Clear range execution — planned' })).toBeDisabled()

  await page.getByRole('button', { name: 'Load delete schema' }).click()
  await expect(page.getByText('Soft delete: true')).toBeVisible()
  await expect(page.getByText(/Delete hash:/)).toBeVisible()
  await page.getByLabel('Memory delete confirmation').fill('WRONG')
  await expect(page.getByRole('button', { name: 'Delete Memory Record' })).toBeDisabled()
  await page.getByLabel('Memory delete confirmation').fill('DELETE_MEMORY_RECORD')
  await page.getByLabel('Memory delete reason').fill('D5B browser delete coverage')
  await page.getByRole('button', { name: 'Delete Memory Record' }).click()
  await expect(page.getByText('Memory record soft-deleted safely.')).toBeVisible()
  await expect(page.locator('.memory-assets').getByRole('button')).toHaveCount(1)
  await expect(page.getByRole('heading', { name: 'Revisions', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Audit events', exact: true })).toBeVisible()
  await expect(page.getByText('delete · success')).toBeVisible()
  await expect(page.getByText('D5B browser delete coverage')).toHaveCount(2)

  await page.getByRole('tab', { name: 'Timeline' }).click()
  await page.getByRole('button', { name: /memory_atom/ }).click()
  await expect(page.getByText('Delete is not enabled for this view')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete unsupported' })).toBeDisabled()
  await expect(page.getByText(/system_prompt/i)).toHaveCount(0)
})

test('ordinary user cannot access Memory Workspace', async ({ page }) => {
  await login(page, 't09-e2e-memory-workspace-user')
  await expect(page.getByRole('button', { name: 'Dialogue Lab' })).toHaveCount(0)
})

test('Memory Workspace has no horizontal overflow at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openWorkspace(page)
  await expect(page.getByLabel('Memory Workspace')).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})