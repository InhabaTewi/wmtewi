import { expect, test, type Page } from '@playwright/test'

// R13-06 acceptance suite.
//
// Runs against the isolated candidate entry (default baseURL, overridden via
// T09_E2E_BASE_URL). Requires T09_E2E_PASSWORD to be the isolated admin password.
// The isolated DB is pre-seeded with:
//   - admin (role=admin)  — the only account
//   - rtx5090-01 worker (NVIDIA RTX 5090, 32768 MB VRAM, qwen2.5-7b-instruct)
const e2ePassword = process.env.T09_E2E_PASSWORD
test.skip(!e2ePassword, 'Requires an explicitly supplied isolated admin password')

async function adminLogin(page: Page) {
  await page.goto('/tewi/')
  await page.getByLabel('用户名或邮箱').fill('admin')
  await page.getByLabel('密码').fill(e2ePassword ?? '')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
}

test.describe('R13-06 统一入口 + Worker 运行时状态验收', () => {
  test('A01 统一入口加载 SPA 登录页', async ({ page }) => {
    await page.goto('/tewi/')
    await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
    await expect(page.getByLabel('用户名或邮箱')).toBeVisible()
    await expect(page.getByLabel('密码')).toBeVisible()
  })

  test('A02 开发登录入口在生产模式隐藏', async ({ page }) => {
    await page.goto('/tewi/')
    await expect(page.getByLabel('开发用户名')).toHaveCount(0)
    await expect(page.getByLabel('管理员开发登录')).toHaveCount(0)
  })

  test('A03 管理员密码登录成功并进入聊天视图', async ({ page }) => {
    await adminLogin(page)
    await expect(page.getByRole('heading', { name: '对话' })).toBeVisible()
    await expect(page.getByRole('button', { name: '聊天' })).toBeVisible()
  })

  test('A04 错误密码安全失败且不泄露状态', async ({ page }) => {
    await page.goto('/tewi/')
    await page.getByLabel('用户名或邮箱').fill('admin')
    await page.getByLabel('密码').fill('definitely-wrong-password')
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await expect(page.getByText('Invalid credentials')).toBeVisible()
    await expect(page.locator('input[type="password"]')).toHaveValue('')
  })

  test('A05 管理员导航暴露全部功能页面', async ({ page }) => {
    await adminLogin(page)
    for (const label of ['聊天', '对话实验室', '本地模型', '管理后台', '四候选审核', '桌面 Agent', '用户管理']) {
      await expect(page.getByRole('button', { name: label })).toBeVisible()
    }
  })

  test('A06 管理后台加载且显示 RTX 5090 worker 运行时状态', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '管理后台' }).click()
    await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible()
    const workersSection = page.locator('section', { hasText: 'Workers' })
    await expect(workersSection.getByText('rtx5090-01 · 已启用')).toBeVisible()
    await expect(workersSection.getByText('NVIDIA RTX 5090 · 32768 MB')).toBeVisible()
    await expect(workersSection.getByText('qwen2.5-7b-instruct')).toBeVisible()
    await expect(workersSection.getByText('llm.inference, tts')).toBeVisible()
  })

  test('A07 管理后台 Provider 显示 cloud 模式且回退关闭', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '管理后台' }).click()
    await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible()
    const provider = page.locator('section', { hasText: 'Provider' })
    await expect(provider.getByText('cloud', { exact: true })).toBeVisible()
    await expect(provider.getByText('unavailable')).toBeVisible()
  })

  test('A08 本地模型控制台总览加载（曾 500）且推理就绪', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '本地模型' }).click()
    await expect(page.getByRole('heading', { name: '本地模型训练与测试中心' })).toBeVisible()
    await expect(page.getByText('1/1 在线')).toBeVisible()
    await expect(page.locator('.status-badge.ready')).toBeVisible()
    await expect(page.getByText('已禁用').first()).toBeVisible()
  })

  test('A09 本地模型 Worker 页显示 GPU/显存/已加载模型', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '本地模型' }).click()
    await page.getByRole('button', { name: 'Worker' }).click()
    await expect(page.getByRole('heading', { name: 'Windows Worker 队列' })).toBeVisible()
    await expect(page.getByText('rtx5090-01 · online · 已启用')).toBeVisible()
    await expect(page.getByText('GPU：NVIDIA RTX 5090 · 显存：32 GB')).toBeVisible()
    await expect(page.getByText('已加载模型：qwen2.5-7b-instruct')).toBeVisible()
  })

  test('A10 对话实验室可达', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '对话实验室' }).click()
    await expect(page.getByRole('heading', { name: '对话实验室' })).toBeVisible()
  })

  test('A11 用户管理可达', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '用户管理' }).click()
    await expect(page.getByRole('heading', { name: '用户管理' })).toBeVisible()
  })

  test('A12 退出登录返回登录页', async ({ page }) => {
    await adminLogin(page)
    await page.getByRole('button', { name: '退出登录' }).click()
    await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
    await expect(page.getByRole('button', { name: '管理后台' })).toHaveCount(0)
  })

  test('A13 390px 窄屏无横向滚动', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await adminLogin(page)
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  })

  test('A14 直接访问受保护路由回落到登录页', async ({ page }) => {
    await page.goto('/tewi/#/admin')
    await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
  })
})
