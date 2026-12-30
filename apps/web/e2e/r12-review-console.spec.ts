import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const reviewEvent = {
  id: 'synthetic-review-1',
  connection_identity: 'qqbot-staging',
  event_type: 'message',
  message_type: 'group',
  session_id: 'qq:group:30003:user:20002',
  target_id: '30003',
  message_id: '5001',
  input_text: '合成审核输入',
  status: 'review_pending',
  is_proactive: false,
  proactive_intent: null,
  persona_id: 'inaba-1',
  persona_version: 'staging-test',
  model_version: 'synthetic-generator',
  generation_parameters: {},
  created_at: '2026-12-16T00:00:00Z',
  candidates: [1, 2, 3, 4].map((order) => ({
    id: `candidate-${order}`,
    generation: 1,
    source_order: order,
    display_order: order,
    content: `合成候选 ${order}`,
    model_version: 'synthetic-generator',
    is_valid: true,
    invalid_reason: null,
  })),
  decision: null,
  outbox: null,
  context_snapshot: { messages: [{ role: 'user', content: '合成审核输入' }] },
}

async function mockApi(page: Page) {
  const decisions: Array<Record<string, unknown>> = []
  const proactiveRequests: Array<Record<string, unknown>> = []
  const preferenceCalls: Array<{ path: string; method: string; body?: Record<string, unknown> }> = []
  let reviewStatus = 'review_pending'
  let preferenceConfig = {
    ranking_enabled: true,
    prompt_adaptation_enabled: true,
    ranker_version: 'r12b-rules-v2',
  }
  let trainingSample = {
    id: 'synthetic-sample-1',
    review_feedback_id: 'synthetic-feedback-1',
    sample_type: 'sft',
    status: 'pending_review',
    preview: '合成审核后的偏好样本',
    quality_flags: ['requires_human_content_review'],
    created_at: '2026-12-16T00:01:00Z',
    reviewed_at: null,
    frozen_dataset_id: null,
  }
  await page.route('**/tewi/**', async (route) => {
    const request = route.request()
    const { pathname } = new URL(request.url())
    if (
      pathname === '/tewi'
      || pathname === '/tewi/'
      || pathname.startsWith('/tewi/@')
      || pathname.startsWith('/tewi/src/')
      || pathname.startsWith('/tewi/node_modules/')
    ) {
      await route.continue()
      return
    }

    if (pathname === '/tewi/auth/dev-login' && request.method() === 'POST') {
      await route.fulfill({
        json: {
          access_token: 'synthetic-browser-token',
          token_type: 'bearer',
          expires_at: '2099-01-01T00:00:00Z',
          user: {
            id: 'synthetic-admin',
            display_name: 'Synthetic Admin',
            username: 'r12-browser-test',
            auth_type: 'password',
            is_active: true,
            is_admin: true,
            role: 'admin',
            permissions: [],
          },
        },
      })
      return
    }
    if (pathname === '/tewi/me') {
      await route.fulfill({
        json: {
          id: 'synthetic-admin',
          display_name: 'Synthetic Admin',
          username: 'r12-browser-test',
          auth_type: 'password',
          is_active: true,
          is_admin: true,
          role: 'admin',
          permissions: [],
        },
      })
      return
    }
    if (pathname === '/tewi/user/sessions') {
      await route.fulfill({ json: [] })
      return
    }
    if (pathname === '/tewi/admin/r12/reviews/modes') {
      await route.fulfill({ json: [] })
      return
    }
    if (pathname === '/tewi/admin/r12/reviewers') {
      await route.fulfill({ json: [] })
      return
    }
    if (pathname === '/tewi/admin/r12/preferences/profiles') {
      await route.fulfill({
        json: [{
          scope_type: 'session',
          scope_key: 'a'.repeat(64),
          version: 2,
          state: {
            topics: {
              '*': {
                closing: {
                  avoid_customer_service: { weight: 1.9, observations: 2 },
                },
              },
            },
          },
          history: [{
            version: 1,
            status: 'superseded',
            restored_from_version: null,
            created_at: '2026-12-15T00:00:00Z',
          }],
          expires_at: null,
          created_at: '2026-12-16T00:00:00Z',
        }],
      })
      return
    }
    if (pathname === '/tewi/admin/r12/preferences/feedback') {
      await route.fulfill({
        json: [{
          review_feedback_id: 'synthetic-feedback-1',
          review_event_id: reviewEvent.id,
          decision_kind: 'edited',
          topic_type: 'technical',
          analysis: {
            signals: [{
              key: 'closing',
              value: 'avoid_customer_service',
              topic_type: '*',
              confidence: 0.95,
              evidence_type: 'explicit_edit',
              reason: 'removed_service_ending',
            }],
          },
          created_at: '2026-12-16T00:01:00Z',
        }],
      })
      return
    }
    if (pathname === '/tewi/admin/r12/preferences/config') {
      if (request.method() === 'PUT') {
        preferenceConfig = request.postDataJSON() as typeof preferenceConfig
        preferenceCalls.push({ path: pathname, method: request.method(), body: preferenceConfig })
      }
      await route.fulfill({ json: preferenceConfig })
      return
    }
    if (pathname === '/tewi/admin/r12/training/samples' && request.method() === 'GET') {
      await route.fulfill({ json: [trainingSample] })
      return
    }
    if (pathname === `/tewi/admin/r12/training/samples/${trainingSample.id}/decision`) {
      trainingSample = {
        ...trainingSample,
        status: (request.postDataJSON() as { approved: boolean }).approved ? 'approved' : 'rejected',
      }
      preferenceCalls.push({
        path: pathname,
        method: request.method(),
        body: request.postDataJSON() as Record<string, unknown>,
      })
      await route.fulfill({ json: trainingSample })
      return
    }
    if (pathname === '/tewi/admin/r12/training/datasets') {
      await route.fulfill({ json: [] })
      return
    }
    if (pathname === '/tewi/admin/r12/preferences/evaluations') {
      await route.fulfill({ json: [] })
      return
    }
    if (pathname === '/tewi/admin/r12/preferences/metrics') {
      await route.fulfill({
        json: {
          data_source: 'recorded_review_feedback',
          feedback_count: 1,
          top1_selection_rate: 0,
          top4_acceptance_rate: 1,
          free_input_rate: 1,
          proactive_approval_rate: null,
          candidate_duplicate_rate: 0,
          persona_consistency: null,
          factual_accuracy: null,
          preference_update_latency_ms: 2,
          quality_note: 'Synthetic browser fixture only.',
        },
      })
      return
    }
    if (pathname === '/tewi/admin/r12/reviews' && request.method() === 'GET') {
      await route.fulfill({ json: [{ ...reviewEvent, status: reviewStatus }] })
      return
    }
    if (pathname === `/tewi/admin/r12/reviews/${reviewEvent.id}`) {
      await route.fulfill({ json: { ...reviewEvent, status: reviewStatus } })
      return
    }
    if (pathname === `/tewi/admin/r12/reviews/${reviewEvent.id}/decision` && request.method() === 'POST') {
      decisions.push(request.postDataJSON() as Record<string, unknown>)
      reviewStatus = 'decided'
      await route.fulfill({
        json: {
          id: 'synthetic-decision-1',
          decision_kind: 'candidate',
          candidate_id: 'candidate-2',
          final_text: '合成候选 2',
          send_requested: true,
          created_at: '2026-12-16T00:01:00Z',
        },
      })
      return
    }
    if (pathname === '/tewi/admin/r12/reviews/proactive' && request.method() === 'POST') {
      proactiveRequests.push(request.postDataJSON() as Record<string, unknown>)
      await route.fulfill({ json: { ...reviewEvent, is_proactive: true, status: 'generation_failed' } })
      return
    }
    await route.fulfill({ status: 404, json: { detail: 'unmocked synthetic request' } })
  })
  return { decisions, proactiveRequests, preferenceCalls }
}

async function loginAsSyntheticAdmin(page: Page) {
  await page.goto('/tewi/#/admin/r12-review')
  await page.getByLabel('开发用户名').fill('r12-browser-test')
  await page.getByLabel('管理员开发登录').check()
  await page.getByRole('button', { name: '开发登录' }).click()
  await expect(page.getByRole('heading', { name: '四候选审核台' })).toBeVisible()
}

function trackBrowserErrors(page: Page) {
  const errors: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('requestfailed', (request) => errors.push(`${request.method()} ${request.url()}: ${request.failure()?.errorText}`))
  return errors
}

test('review console selects a candidate and submits a synthetic decision', async ({ page }) => {
  const { decisions } = await mockApi(page)
  const browserErrors = trackBrowserErrors(page)
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginAsSyntheticAdmin(page)

  await expect(page.locator('.r12-original-text')).toContainText('合成审核输入')
  await page.getByRole('radio').nth(1).check()
  expect(decisions).toEqual([])
  page.on('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: '最终确认并加入发送队列' }).click()
  await expect(page.locator('.r12-alert[role="status"]')).toContainText('等待连接消费者回执')
  expect(decisions).toEqual([
    {
      decision_kind: 'candidate',
      candidate_order: 2,
      send: true,
    },
  ])
  expect(browserErrors).toEqual([])
})

test('review console creates a proactive review intent without sending it', async ({ page }) => {
  const { proactiveRequests } = await mockApi(page)
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginAsSyntheticAdmin(page)

  await page.getByLabel('稳定连接身份').nth(0).fill('qqbot-staging')
  await page.getByLabel('目标类型').selectOption('group')
  await page.getByLabel('目标 ID').fill('synthetic-group')
  await page.getByLabel('发言意图').fill('合成的主动发言意图')
  await page.getByRole('button', { name: '创建审核任务' }).click()

  await expect(page.locator('.r12-alert[role="status"]')).toContainText('主动发言审核任务已创建')
  expect(proactiveRequests).toHaveLength(1)
  expect(proactiveRequests[0]).toMatchObject({
    connection_identity: 'qqbot-staging',
    target_type: 'group',
    target_id: 'synthetic-group',
    intent: '合成的主动发言意图',
  })
  expect(proactiveRequests[0].idempotency_key).toEqual(expect.any(String))
})

test('review console fits a 390px mobile viewport without horizontal overflow', async ({ page }) => {
  await mockApi(page)
  const browserErrors = trackBrowserErrors(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsSyntheticAdmin(page)

  await expect(page.getByRole('heading', { name: '四候选审核台' })).toBeVisible()
  await expect(page.getByText('合成候选 4')).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  expect(browserErrors).toEqual([])
})

test('review draft survives a page reload and is cleared after a decision', async ({ page }) => {
  const { decisions } = await mockApi(page)
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginAsSyntheticAdmin(page)
  await page.getByRole('radio').nth(1).check()
  await page.getByLabel('基于所选候选编辑').fill('合成编辑稿，刷新后仍应恢复')
  await page.reload()
  await expect(page.getByLabel('基于所选候选编辑')).toHaveValue('合成编辑稿，刷新后仍应恢复')
  expect(decisions).toEqual([])
  page.on('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: '最终确认编辑稿' }).click()
  await expect(page.getByLabel('基于所选候选编辑')).toHaveValue('')
})

test('preference learning, sample review, and ranking controls work in Chromium', async ({ page }) => {
  const { preferenceCalls } = await mockApi(page)
  const browserErrors = trackBrowserErrors(page)
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginAsSyntheticAdmin(page)

  await expect(page.getByRole('heading', { name: '偏好与训练工厂' })).toBeVisible()
  await expect(page.getByText('会话临时 · v2')).toBeVisible()
  await expect(page.locator('.r12b-profile-signals')).toContainText('避免客服式结尾')
  await page.screenshot({ path: 'test-results/r12b-preferences-desktop.png', fullPage: true })
  await page.getByRole('button', { name: '批准样本', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('样本已批准')
  await expect(page.getByText('没有待审核样本。')).toBeVisible()

  const rankingSwitch = page.getByRole('checkbox', { name: '启用规则候选排序' })
  await rankingSwitch.click()
  await expect(rankingSwitch).not.toBeChecked()
  await expect(page.getByText('排序器：r12b-rules-v2')).toBeVisible()
  expect(preferenceCalls).toContainEqual({
    path: '/tewi/admin/r12/preferences/config',
    method: 'PUT',
    body: {
      ranking_enabled: false,
      prompt_adaptation_enabled: true,
    },
  })
  expect(preferenceCalls.some((call) => call.path.endsWith('/decision'))).toBe(true)
  expect(browserErrors).toEqual([])
})

test('preference learning console fits a 390px mobile viewport', async ({ page }) => {
  const browserErrors = trackBrowserErrors(page)
  await mockApi(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsSyntheticAdmin(page)

  await expect(page.getByRole('heading', { name: '偏好与训练工厂' })).toBeVisible()
  await expect(page.getByRole('button', { name: '批准样本', exact: true })).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: 'test-results/r12b-preferences-mobile-390.png', fullPage: true })
  expect(browserErrors).toEqual([])
})
