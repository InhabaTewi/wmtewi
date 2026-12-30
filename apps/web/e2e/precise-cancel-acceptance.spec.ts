/**
 * WMTEWI R13-03 精确取消真实验收 — 真实浏览器 + 真实后端 + 真实 Worker。
 *
 * 与 chat-runtime.spec.ts 不同，本 spec 不做任何路由 mock，直接通过 Vite 代理
 * 访问真实云端 Core（VITE_API_PROXY_TARGET）与真实 GPU Worker（llama-server）。
 *
 * 运行前置条件：
 *   1. Vite dev server 已启动并代理到真实 Core：
 *        VITE_API_PROXY_TARGET=http://127.0.0.1:25116 VITE_ENABLE_DEV_LOGIN=false npm run dev
 *   2. 提供真实测试账户（不得硬编码凭据到仓库）：
 *        T09_E2E_BASE_URL=http://127.0.0.1:<port> \
 *        T09_E2E_USERNAME=<username> \
 *        T09_E2E_PASSWORD=<secret> \
 *        npx playwright test e2e/precise-cancel-acceptance.spec.ts
 *
 * 未提供账户时自动跳过，避免污染默认 mocked 测试套件。
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

const USERNAME = process.env.T09_E2E_USERNAME ?? ''
const PASSWORD = process.env.T09_E2E_PASSWORD ?? ''

// 触发长生成（约 10s），为「生成中点击停止」留出可靠窗口。
const LONG_PROMPT =
  '请非常详细地讲解汽车差速器的工作原理，包括它的历史背景、机械结构、' +
  '为什么转弯时需要它、以及不同类型差速器的优缺点。请尽量详细、分多个段落说明。'

test.describe('精确取消真实验收（真实后端）', () => {
  test.skip(!USERNAME || !PASSWORD, '未提供 T09_E2E_USERNAME / T09_E2E_PASSWORD，跳过真实后端验收')

  test.setTimeout(180_000)

  async function loginToken(request: APIRequestContext): Promise<string> {
    const response = await request.post('/auth/login', {
      data: { identifier: USERNAME, password: PASSWORD },
    })
    expect(response.ok(), '登录应成功').toBeTruthy()
    const body = await response.json()
    return body.access_token as string
  }

  async function openApp(page: Page, token: string): Promise<void> {
    await page.addInitScript((value) => localStorage.setItem('inaba.web.access_token', value), token)
    await page.goto('/')
    await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
  }

  async function newSession(page: Page): Promise<void> {
    await page.getByRole('button', { name: '新建会话' }).click()
    await expect(page.getByLabel('消息内容')).toBeVisible()
  }

  async function sendLong(page: Page): Promise<void> {
    await page.getByLabel('消息内容').fill(LONG_PROMPT)
    await page.getByRole('button', { name: '发送', exact: true }).click()
    await expect(page.getByRole('button', { name: '停止生成' })).toBeVisible()
  }

  async function cancelInFlight(page: Page): Promise<void> {
    // 留出约 1.5s 让 Worker 真正开始底层推理，再点击停止。
    await page.waitForTimeout(1500)
    await page.getByRole('button', { name: '停止生成' }).click()
    await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: '停止生成' })).toHaveCount(0)
  }

  test('1. 生成中点击停止', async ({ page, request }) => {
    const token = await loginToken(request)
    await openApp(page, token)
    await newSession(page)
    await sendLong(page)
    await cancelInFlight(page)
  })

  test('2. 停止后立即发送新消息', async ({ page, request }) => {
    const token = await loginToken(request)
    await openApp(page, token)
    await newSession(page)
    await sendLong(page)
    await cancelInFlight(page)

    await page.getByLabel('消息内容').fill('你好')
    await page.getByRole('button', { name: '发送', exact: true }).click()
    // 取消后模型可继续使用，新的短消息应正常生成出回复。
    await expect(page.locator('.assistant-message')).toHaveCount(1, { timeout: 60_000 })
  })

  test('5. 重复点击停止', async ({ page, request }) => {
    const token = await loginToken(request)
    await openApp(page, token)
    await newSession(page)
    await sendLong(page)
    await page.waitForTimeout(800)
    const stop = page.getByRole('button', { name: '停止生成' })
    await stop.click()
    // 第二次点击可能在按钮消失后触发，属幂等无害，需容忍元素已消失。
    await stop.click({ timeout: 2000 }).catch(() => {})
    await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible()
    await expect(page.locator('.error-banner')).toHaveCount(0)
  })

  test('6. 停止后切换会话', async ({ page, request }) => {
    const token = await loginToken(request)
    await openApp(page, token)
    await newSession(page)
    await sendLong(page)
    await cancelInFlight(page)

    // 记录当前（新建）会话标题，再创建另一个会话并切回，确认停止后切换会话不会卡在生成态。
    // 测试账户为共享账户，会话总数不可断言为固定值。
    const activeTitle = await page.locator('.session-item.active span').first().textContent()
    await newSession(page)
    await expect(page.locator('.session-item.active')).toHaveCount(1)
    // 切回原会话（列表按更新时间倒序，原会话现在位于索引 1）。
    await page.locator('.session-item').nth(1).click()
    await expect(page.getByLabel('消息内容')).toBeVisible()
    await expect(page.locator('.error-banner')).toHaveCount(0)
    const switchedTitle = await page.locator('.session-item.active span').first().textContent()
    expect(switchedTitle).toBe(activeTitle)
  })

  test('7. 取消后刷新页面', async ({ page, request }) => {
    const token = await loginToken(request)
    await openApp(page, token)
    await newSession(page)
    await sendLong(page)
    await cancelInFlight(page)

    await page.reload()
    await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
    await expect(page.getByLabel('消息内容')).toBeVisible()
    await expect(page.locator('.error-banner')).toHaveCount(0)
  })

  test('10. 取消后模型资源可继续使用', async ({ page, request }) => {
    const token = await loginToken(request)
    await openApp(page, token)
    await newSession(page)
    await sendLong(page)
    await cancelInFlight(page)

    await page.getByLabel('消息内容').fill('用一句话介绍你自己')
    await page.getByRole('button', { name: '发送', exact: true }).click()
    const reply = page.locator('.assistant-message .message-content').first()
    await expect(reply).toBeVisible({ timeout: 60_000 })
    await expect(reply).not.toHaveText('', { timeout: 60_000 })
  })
})
