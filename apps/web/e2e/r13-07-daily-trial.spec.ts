import { randomBytes } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

test.use({ trace: 'off', screenshot: 'off', video: 'off' })

type Account = { name: string; password: string }
type Fixture = { title: string; code: string; file: string }
type Work = { id: string; kind: string; state: string; result_id: string | null }

function privateJson<T>(path: string): T {
  return JSON.parse(readFileSync(path, 'utf8').replace(/^\uFEFF/, '')) as T
}

async function login(page: Page, account: Account) {
  await page.getByLabel('用户名或邮箱').fill(account.name)
  await page.getByLabel('密码').fill(account.password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('navigation', { name: '应用导航' })).toBeVisible()
}

test('R13-07 enabled personal workspace indexes a real file and uses its citations', async ({ page }) => {
  test.skip(process.env.R13_07_CANDIDATE_MODE !== 'enabled', 'Opt in to the isolated live candidate')
  test.setTimeout(360_000)
  page.setDefaultTimeout(12_000)
  const base = process.env.T09_E2E_BASE_URL
  const release = process.env.R13_07_CORE_SHA
  const fixtureDirectory = process.env.R13_07_FIXTURE_DIR
  const accountFile = process.env.R13_07_ACCOUNT_FILE
  if (!base || !release || !fixtureDirectory || !accountFile) {
    throw new Error('Enabled candidate requires explicit loopback URL, deployed SHA, private fixture and synthetic account files')
  }
  const url = new URL(base)
  if (url.origin !== 'http://127.0.0.1:25327' || url.pathname !== '/tewi/' || !/^[0-9a-f]{40}$/.test(release)) {
    throw new Error('Live acceptance is restricted to the pinned R13-07 candidate')
  }
  const account = privateJson<{ a: Account }>(accountFile).a
  if (!account.name.startsWith('r13-07-synthetic-a-')) throw new Error('Use only an isolated synthetic account')
  const fixture = privateJson<{ a: { txt: Fixture } }>(join(fixtureDirectory, 'manifest.json')).a.txt
  const build = await page.request.get(new URL('build-info.json', url).href)
  expect(build.ok()).toBe(true)
  expect(await build.json()).toMatchObject({ commit: release, app_base: '/tewi/', api_base: '/tewi' })
  const workdir = page.getByRole('button', { name: '记忆与知识库', exact: true })
  const responseFor = (method: string, path: string) => page.waitForResponse((response) =>
    response.request().method() === method && new URL(response.url()).pathname === `/tewi${path}`)
  const suffix = randomBytes(5).toString('hex')
  const collectionName = `Synthetic browser ${suffix}`
  const memoryText = `我的虚构绿叶俱乐部会员号是 BW-${suffix}。`

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(url.href)
  await login(page, account)
  await expect(page.getByRole('button', { name: '用户管理', exact: true })).toHaveCount(0)
  await page.goto(new URL('#/users', url).href)
  await expect(page.getByRole('heading', { name: '无权限' })).toBeVisible()
  await workdir.click()
  await expect(page.getByRole('heading', { name: '记忆与知识库' })).toBeVisible()
  const policy = page.getByLabel('自动记忆策略')
  const savePolicy = responseFor('PUT', '/user/memory/policy')
  await policy.selectOption('explicit')
  expect((await savePolicy).status()).toBe(200)
  const reviewPolicy = responseFor('PUT', '/user/memory/policy')
  await policy.selectOption('review')
  expect((await reviewPolicy).status()).toBe(200)

  const save = responseFor('POST', '/user/memory')
  await page.getByLabel('手动添加记忆').fill(memoryText)
  await page.getByRole('button', { name: '添加记忆', exact: true }).click()
  expect((await save).status()).toBe(201)
  const memo = page.locator('li').filter({ hasText: memoryText })
  await memo.getByRole('button', { name: '纠正', exact: true }).click()
  const revised = memoryText + ' 仅供本人使用。'
  await page.getByLabel('纠正记忆').fill(revised)
  await page.getByRole('button', { name: '保存更正', exact: true }).click()
  const current = page.locator('li').filter({ hasText: revised })
  await expect(current).toContainText('v2')
  page.once('dialog', (dialog) => dialog.accept())
  await current.getByRole('button', { name: '遗忘', exact: true }).click()
  await expect(current).toHaveCount(0)

  const created = responseFor('POST', '/user/knowledge/collections')
  await page.getByLabel('集合名称').fill(collectionName)
  await page.getByRole('button', { name: '创建集合', exact: true }).click()
  const response = await created
  expect(response.status()).toBe(201)
  const { id } = await response.json() as { id: string }
  await page.getByLabel('后台索引', { exact: true }).check()
  const authHeaders = async () => ({
    Authorization: `Bearer ${await page.evaluate(() => localStorage.getItem('inaba.web.access_token') ?? '')}`,
  })
  const workPath = new URL('user/work?limit=100', url).href
  async function currentWork() {
    const listing = await page.request.get(workPath, { headers: await authHeaders() })
    expect(listing.status()).toBe(200)
    return await listing.json() as Work[]
  }
  const before = new Set((await currentWork()).map((work) => work.id))
  const upload = responseFor('POST', `/user/knowledge/collections/${id}/files`)
  await page.locator('input[type="file"]').setInputFiles(join(fixtureDirectory, 'a', fixture.file))
  expect((await upload).status()).toBe(202)
  const documentPath = new URL(`user/knowledge/collections/${id}/documents`, url).href
  await expect.poll(async () => {
    const result = await page.request.get(documentPath, { headers: await authHeaders() })
    expect(result.status()).toBe(200)
    const documents = await result.json() as { id: string; source_uri: string }[]
    const document = documents.find((item) => item.source_uri === fixture.file)
    if (!document) return null
    return (await currentWork()).find((work) =>
      !before.has(work.id) && work.kind === 'index_document' && work.result_id === document.id)?.state
  }, { timeout: 60_000 }).toBe('completed')
  await page.getByRole('button', { name: '刷新后台任务', exact: true }).click()
  await expect(page.getByText(`${fixture.file} · v1 · 已索引`, { exact: false })).toBeVisible()
  await expect(page.getByText('索引文档 · 已完成', { exact: false }).first()).toBeVisible()
  await page.getByLabel('检索问题').fill(`${fixture.title} calibration reference`)
  await page.getByRole('button', { name: '检索', exact: true }).click()
  await expect(page.getByText(fixture.code, { exact: false }).first()).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391)

  await page.setViewportSize({ width: 1280, height: 860 })
  await page.getByRole('button', { name: '聊天', exact: true }).click()
  await page.getByRole('button', { name: '新建会话' }).click()
  await page.getByLabel('模型模式').selectOption('LOCAL_ONLY')
  await page.getByLabel('仅在找到资料时回答').check()
  const send = page.waitForResponse((res) => res.request().method() === 'POST' &&
    /^\/tewi\/user\/sessions\/[^/]+\/messages$/.test(new URL(res.url()).pathname), { timeout: 180_000 })
  await page.getByLabel('消息内容').fill(`根据知识库，${fixture.title} 的校准参考编号是什么？只回答编号。`)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  const turn = await send
  expect(turn.status()).toBe(200)
  await expect(page.locator('.assistant-message').last()).toContainText(fixture.code)
  await page.getByText('检索参考', { exact: true }).last().click()
  await expect(page.locator('.message-sources').last()).toContainText(fixture.file)
  const sources = page.locator('.message-sources').last()
  const ownSource = sources.getByRole('listitem').filter({ hasText: fixture.file }).first()
  await ownSource.getByRole('button', { name: '查看原文片段', exact: true }).click()
  await expect(ownSource).toContainText(fixture.code)
  await page.reload()
  await expect(page.getByRole('navigation', { name: '应用导航' })).toBeVisible()
  await workdir.click()
  await expect(page.getByLabel('当前集合').locator('option').filter({ hasText: collectionName })).toHaveCount(1)
  await page.getByRole('button', { name: '退出登录', exact: true }).click()
  await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
})
