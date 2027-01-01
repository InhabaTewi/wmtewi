import { randomBytes } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'

const adminPasswordFile = process.env.R13_07_ADMIN_PASSWORD_FILE
const fixtureDirectory = process.env.R13_07_FIXTURE_DIR
const baseUrl = process.env.T09_E2E_BASE_URL ?? 'http://127.0.0.1:25227/tewi/'
const apiBase = new URL('.', baseUrl).toString().replace(/\/$/, '')

async function login(page: import('@playwright/test').Page, username: string, password: string) {
  await page.goto(baseUrl)
  await page.getByLabel('用户名或邮箱').fill(username)
  await page.getByLabel('密码').fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.getByRole('navigation', { name: '应用导航' }).waitFor()
}

test('R13-07 isolated candidate browser acceptance without model-dependent claims', async ({ page, browser }) => {
  test.skip(process.env.R13_07_CANDIDATE_MODE !== 'disabled', 'Historical feature-disabled candidate only')
  test.skip(!adminPasswordFile || !fixtureDirectory, 'Requires protected candidate admin password and synthetic document fixtures')
  if (!adminPasswordFile || !fixtureDirectory) throw new Error('Candidate browser-test prerequisites were not supplied')
  test.setTimeout(180_000)

  const adminPassword = readFileSync(adminPasswordFile, 'utf8').trim()
  const suffix = Date.now().toString(36)
  const viewerName = `r13-07-synthetic-${suffix}`
  const viewerPassword = `Vw${randomBytes(20).toString('base64url')}7A`
  const adminMemory = `My cat is named CopperMoth${suffix}`
  const replacementMemory = `My cat is named JadeMoth${suffix}`
  const correctionMemory = `My cat is named AmberMoth${suffix}`
  const rejectedMemory = `My cat is named SapphireMoth${suffix}`
  let adminToken = ''
  let viewerToken = ''
  let adminSessionId = ''
  let memoryId = ''
  let collectionId = ''
  let viewerContext: Awaited<ReturnType<typeof browser.newContext>> | undefined

  try {
    await page.goto(baseUrl)
    await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
    await login(page, 'r13-07-admin', adminPassword)
    adminToken = await page.evaluate(() => localStorage.getItem('inaba.web.access_token') ?? '')
    expect(adminToken).not.toBe('')

    const adminSessionResponse = page.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/user/sessions'))
    await page.getByRole('button', { name: '新建会话' }).click()
    const adminSession = await adminSessionResponse
    expect(adminSession.ok()).toBe(true)
    adminSessionId = (await adminSession.json()).id as string
    expect(adminSessionId).not.toBe('')

    await page.getByRole('button', { name: '用户管理', exact: true }).click()
    await expect(page.getByRole('heading', { name: '用户管理' })).toBeVisible()
    await page.getByLabel('用户名', { exact: true }).fill(viewerName)
    await page.getByLabel('显示名', { exact: true }).fill(`Synthetic viewer ${suffix}`)
    await page.locator('.user-create select').selectOption('viewer')
    await page.getByLabel('初始密码', { exact: true }).fill(viewerPassword)
    await page.getByLabel('确认密码', { exact: true }).fill(viewerPassword)
    const createViewerResponse = page.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/admin/users'))
    await page.getByRole('button', { name: '创建用户', exact: true }).click()
    expect((await createViewerResponse).status()).toBe(201)
    await expect(page.getByRole('status').filter({ hasText: '用户已创建' })).toBeVisible()

    viewerContext = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const viewerPage = await viewerContext.newPage()
    await login(viewerPage, viewerName, viewerPassword)
    viewerToken = await viewerPage.evaluate(() => localStorage.getItem('inaba.web.access_token') ?? '')
    expect(viewerToken).not.toBe('')
    await expect(viewerPage.getByRole('button', { name: '用户管理', exact: true })).toHaveCount(0)
    await expect(viewerPage.getByRole('button', { name: '管理后台', exact: true })).toHaveCount(0)
    expect((await viewerContext.request.get(`${apiBase}/admin/users`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    })).status()).toBe(403)
    await viewerPage.goto(`${baseUrl}#/users`)
    await expect(viewerPage.getByRole('heading', { name: '无权限' })).toBeVisible()

    const viewerSessionResponse = viewerPage.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/user/sessions'))
    await viewerPage.getByRole('button', { name: '新建会话' }).click()
    const viewerSession = await viewerSessionResponse
    expect(viewerSession.ok()).toBe(true)
    const viewerSessionId = (await viewerSession.json()).id as string
    expect(viewerSessionId).not.toBe(adminSessionId)
    const viewerSessionsResponse = await viewerContext.request.get(`${apiBase}/user/sessions`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    })
    const viewerSessions = await viewerSessionsResponse.json() as { id: string }[]
    expect(viewerSessions.map((session) => session.id)).toContain(viewerSessionId)
    expect(viewerSessions.map((session) => session.id)).not.toContain(adminSessionId)
    expect((await viewerContext.request.get(
      `${apiBase}/user/sessions/${encodeURIComponent(adminSessionId)}/messages`,
      { headers: { Authorization: `Bearer ${viewerToken}` } },
    )).status()).toBe(404)
    const ownHistory = await page.request.get(
      `${apiBase}/user/sessions/${encodeURIComponent(adminSessionId)}/messages`,
      { headers: { Authorization: `Bearer ${adminToken}` } },
    )
    expect(ownHistory.ok()).toBe(true)
    expect(await ownHistory.json()).toEqual([])

    await page.getByRole('button', { name: '记忆与知识库', exact: true }).click()
    await expect(page.getByRole('heading', { name: '记忆与知识库' })).toBeVisible()
    const memoryPolicy = page.getByLabel('自动记忆策略')
    const startingPolicy = await memoryPolicy.inputValue()
    expect(['off', 'review', 'automatic']).toContain(startingPolicy)
    if (startingPolicy !== 'review') {
      await memoryPolicy.selectOption('review')
      await expect(memoryPolicy).toHaveValue('review')
    }
    await memoryPolicy.selectOption('off')
    await expect(memoryPolicy).toHaveValue('off')

    const memoryResponse = page.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/user/memory'))
    await page.getByLabel('手动添加记忆').fill(adminMemory)
    await page.getByRole('button', { name: '添加记忆', exact: true }).click()
    const createdMemory = await memoryResponse
    expect(createdMemory.status()).toBe(201)
    memoryId = (await createdMemory.json()).id as string
    const firstMemory = page.locator('.personal-workspace li').filter({ hasText: adminMemory })
    await expect(firstMemory).toBeVisible()
    expect((await viewerContext.request.get(`${apiBase}/user/memory`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    })).status()).toBe(200)
    const viewerMemories = await (await viewerContext.request.get(`${apiBase}/user/memory`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    })).json() as unknown[]
    expect(viewerMemories).toEqual([])
    expect((await viewerContext.request.patch(`${apiBase}/user/memory/${encodeURIComponent(memoryId)}`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
      data: { content: 'Synthetic unauthorized edit' },
    })).status()).toBe(404)

    await firstMemory.getByRole('button', { name: '纠正', exact: true }).click()
    await page.getByLabel('纠正记忆').fill(replacementMemory)
    await page.getByRole('button', { name: '保存更正', exact: true }).click()
    await expect(page.locator('.personal-workspace li').filter({ hasText: replacementMemory })).toBeVisible()

    const conflictResponse = page.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/user/memory'))
    await page.getByLabel('手动添加记忆').fill(`My cat is named CopperMoth${suffix}`)
    await page.getByRole('button', { name: '添加记忆', exact: true }).click()
    expect((await conflictResponse).status()).toBe(201)
    const conflictMemory = page.locator('.personal-workspace li').filter({ hasText: `My cat is named CopperMoth${suffix}` })
    await conflictMemory.getByRole('button', { name: '确认并替换旧记忆', exact: true }).click()
    await expect(conflictMemory.getByText(/已确认/)).toBeVisible()

    const correctedMemory = page.locator('.personal-workspace li').filter({ hasText: `My cat is named CopperMoth${suffix}` })
    await correctedMemory.getByRole('button', { name: '纠正', exact: true }).click()
    await page.getByLabel('纠正记忆').fill(correctionMemory)
    await page.getByRole('button', { name: '保存更正', exact: true }).click()
    const currentMemory = page.locator('.personal-workspace li').filter({ hasText: correctionMemory })
    await expect(currentMemory).toBeVisible()
    await expect(currentMemory.getByText(/v4/)).toBeVisible()

    const rejectedResponse = page.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/user/memory'))
    await page.getByLabel('手动添加记忆').fill(rejectedMemory)
    await page.getByRole('button', { name: '添加记忆', exact: true }).click()
    expect((await rejectedResponse).status()).toBe(201)
    const candidate = page.locator('.personal-workspace li').filter({ hasText: rejectedMemory })
    page.once('dialog', (dialog) => dialog.accept())
    await candidate.getByRole('button', { name: '拒绝并遗忘', exact: true }).click()
    await expect(candidate).toHaveCount(0)
    await expect(currentMemory).toBeVisible()
    page.once('dialog', (dialog) => dialog.accept())
    await currentMemory.getByRole('button', { name: '遗忘', exact: true }).click()
    await expect(currentMemory).toHaveCount(0)
    await expect(page.getByText('没有符合条件的记忆。')).toBeVisible()

    const collectionName = `Synthetic private ${suffix}`
    const collectionResponse = page.waitForResponse((response) =>
      response.request().method() === 'POST' && response.url().endsWith('/tewi/user/knowledge/collections'))
    await page.getByLabel('集合名称').fill(collectionName)
    await page.getByRole('button', { name: '创建集合', exact: true }).click()
    const createdCollection = await collectionResponse
    expect(createdCollection.status()).toBe(201)
    collectionId = (await createdCollection.json()).id as string
    await expect(page.getByText('此集合没有已索引的文档。')).toBeVisible()
    const viewerCollections = await (await viewerContext.request.get(`${apiBase}/user/knowledge/collections`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    })).json() as unknown[]
    expect(viewerCollections).toEqual([])
    expect((await viewerContext.request.get(
      `${apiBase}/user/knowledge/collections/${encodeURIComponent(collectionId)}/documents`,
      { headers: { Authorization: `Bearer ${viewerToken}` } },
    )).status()).toBe(404)

    for (const filename of ['synthetic.txt', 'synthetic.md', 'synthetic.docx', 'synthetic.pdf', 'synthetic.xlsx']) {
      const uploadResponse = page.waitForResponse((response) => {
        const url = new URL(response.url())
        return response.request().method() === 'POST'
          && url.pathname.includes('/files')
          && url.searchParams.get('filename') === filename
      })
      await page.locator('input[type="file"]').setInputFiles(join(fixtureDirectory, filename))
      const response = await uploadResponse
      expect(response.status()).toBe(503)
      await expect(page.locator('.personal-workspace [role="alert"]')).toContainText('Private GTE indexing is not configured')
      await expect(page.locator('.personal-workspace fieldset').nth(1)).toBeEnabled()
    }
    await expect(page.getByText('此集合没有已索引的文档。')).toBeVisible()
    await page.getByLabel('检索问题').fill('Synthetic no-model search')
    await page.getByRole('button', { name: '检索', exact: true }).click()
    await expect(page.locator('.personal-workspace [role="alert"]')).toContainText('Private GTE indexing is not configured')
    const workResponse = page.waitForResponse((response) =>
      response.request().method() === 'GET' && response.url().endsWith('/tewi/user/work'))
    await page.getByRole('button', { name: '刷新后台任务', exact: true }).click()
    expect((await workResponse).status()).toBe(503)
    await expect(page.locator('.personal-workspace [role="alert"]')).toContainText('Personal work is not enabled')

    await page.reload()
    await expect(page.getByRole('navigation', { name: '应用导航' })).toBeVisible()
    await page.getByRole('button', { name: '记忆与知识库', exact: true }).click()
    await expect(page.getByLabel('自动记忆策略')).toHaveValue('off')
    await expect(page.getByLabel('当前集合').locator('option', { hasText: collectionName })).toHaveCount(1)

    await page.getByRole('button', { name: '管理后台', exact: true }).click()
    await expect(page.getByText('没有已注册 Worker。')).toBeVisible()
    await page.getByRole('button', { name: '聊天', exact: true }).click()
    const runtimeStatus = page.locator('.chat-runtime [role="status"]')
    await expect(runtimeStatus).toBeVisible()
    const runtimeText = await runtimeStatus.innerText()
    expect(`${runtimeText}${await page.locator('.chat-runtime').innerText()}`).toMatch(/不可用|离线|暂无可用模式/)
    await expect(page.getByRole('button', { name: '发送', exact: true })).toBeDisabled()

    await viewerPage.goto(baseUrl)
    await viewerPage.getByRole('button', { name: '记忆与知识库', exact: true }).click()
    await expect(viewerPage.getByRole('heading', { name: '记忆与知识库' })).toBeVisible()
    await expect(viewerPage.getByText('没有符合条件的记忆。')).toBeVisible()
    await expect(viewerPage.getByLabel('当前集合').locator('option', { hasText: collectionName })).toHaveCount(0)
    expect(await viewerPage.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391)

    await viewerPage.getByRole('button', { name: '退出登录', exact: true }).click()
    await expect(viewerPage.getByRole('heading', { name: '登录' })).toBeVisible()
    await page.getByRole('button', { name: '用户管理', exact: true }).click()
    const viewerRow = page.locator('.user-list article').filter({ hasText: viewerName })
    await expect(viewerRow).toBeVisible()
    page.once('dialog', (dialog) => dialog.accept())
    await viewerRow.getByRole('button', { name: '禁用', exact: true }).click()
    await expect(viewerRow).toContainText('已禁用')
    await page.getByRole('button', { name: '退出登录', exact: true }).click()
    await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
  } finally {
    await viewerContext?.close()
  }
})
