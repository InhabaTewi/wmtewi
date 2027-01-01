import { expect, test } from '@playwright/test'

test.use({
  viewport: { width: 390, height: 844 },
  channel: 'chrome',
})

test('manages real private documents and memory settings on mobile', async ({ page }) => {
  test.skip(process.env.R13_07_SYNTHETIC_BROWSER !== '1', 'Requires the isolated synthetic Core and real GTE')
  const suffix = Date.now().toString()
  await page.goto('/')
  await page.getByRole('button', { name: '开发登录', exact: true }).click()
  await page.getByRole('button', { name: '记忆与知识库' }).click()
  await expect(page.getByRole('heading', { name: '记忆与知识库' })).toBeVisible()
  await page.getByLabel('自动记忆策略').selectOption('high_confidence')
  await expect(page.getByLabel('自动记忆策略')).toHaveValue('high_confidence')
  await page.getByLabel('集合名称').fill(`Mobile synthetic ${suffix}`)
  await page.getByRole('button', { name: '创建集合' }).click()
  await page.getByLabel('上传文档').setInputFiles({
    name: `mobile-${suffix}.md`,
    mimeType: 'text/markdown',
    buffer: Buffer.from('# Granite Mobile Beacon\n\nThe registered beacon code is AURIC-8124.'),
  })

  await expect(page.getByText(`mobile-${suffix}.md · v1 · 已索引`)).toBeVisible()
  await page.getByLabel('检索问题').fill('What is the Granite Mobile Beacon code?')
  await page.getByRole('button', { name: '检索', exact: true }).click()
  await expect(page.getByText(/AURIC-8124/)).toBeVisible()
  await page.getByRole('button', { name: '重新索引' }).click()
  await expect(page.getByText(`mobile-${suffix}.md · v2 · 已索引`)).toBeVisible()
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: '删除文档' }).click()
  await expect(page.getByText('此集合没有已索引的文档。')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391)
})

test('confirms, corrects, and forgets owner memory on desktop', async ({ page }) => {
  test.skip(process.env.R13_07_SYNTHETIC_BROWSER !== '1', 'Requires the isolated synthetic Core and real Qwen')
  test.setTimeout(120_000)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await page.getByRole('button', { name: '开发登录', exact: true }).click()
  await page.getByRole('button', { name: '记忆与知识库' }).click()
  await page.getByLabel('自动记忆策略').selectOption('review')
  await expect(page.getByLabel('自动记忆策略')).toHaveValue('review')
  await page.getByRole('button', { name: '聊天', exact: true }).click()
  await page.getByRole('button', { name: '新建会话' }).click()
  const label = `CopperStar ${Date.now().toString(36)}`
  await page.getByLabel('消息内容').fill(`Please remember that this synthetic fixture is named ${label}`)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.assistant-message')).toBeVisible({ timeout: 60_000 })
  await page.getByRole('button', { name: '记忆与知识库' }).click()
  const candidate = page.locator('li').filter({ hasText: `this synthetic fixture is named ${label}` })
  await expect(candidate.getByText('待确认', { exact: false })).toBeVisible()
  await candidate.getByRole('button', { name: '确认', exact: true }).click()
  await expect(candidate.getByText('已确认', { exact: false })).toBeVisible()
  await candidate.getByRole('button', { name: '纠正', exact: true }).click()
  await page.getByLabel('纠正记忆').fill(`Renamed synthetic fixture ${label}`)
  await page.getByRole('button', { name: '保存更正' }).click()
  const corrected = page.locator('li').filter({ hasText: `Renamed synthetic fixture ${label}` })
  await expect(corrected.getByText('v2', { exact: false })).toBeVisible()
  page.once('dialog', (dialog) => dialog.accept())
  await corrected.getByRole('button', { name: '遗忘', exact: true }).click()
  await expect(corrected).toHaveCount(0)

  await page.getByRole('button', { name: '聊天', exact: true }).click()
  await page.getByRole('button', { name: '新建会话' }).click()
  await page.getByLabel('仅在找到资料时回答').check()
  await page.getByLabel('消息内容').fill('Which registry lists the fictional gem pelagion?')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.assistant-message')).toContainText('未找到足以回答该问题的可核验资料。')
})
