import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'

async function openChat(page: Page, enabled = true) {
  const runtime = {
    enabled, modes: ['LOCAL_ONLY', 'EXTERNAL_ONLY', 'HYBRID_AGENT'], default_mode: 'LOCAL_ONLY',
    models: [{ model_type: 'LLM', state: 'LOADING', active_requests: 0, available: true }],
    queue_depth: 2, external_analysis_allowed: true,
  }
  const messages = [{ id: 'u', role: 'user', content: '问题' }, { id: 'm', role: 'assistant', content: '回复' }]
  const sends: Record<string, unknown>[] = []
  let polls = 0
  await page.addInitScript(() => localStorage.setItem('inaba.web.access_token', 'synthetic-token'))
  await page.route('**/*', async (route) => {
    const request = route.request()
    const { pathname } = new URL(request.url())
    if (pathname === '/tewi/') return route.fulfill({ path: join('dist', 'index.html') })
    const asset = pathname.match(/\/assets\/([\w.-]+)$/)
    if (asset) return route.fulfill({ path: join('dist', 'assets', asset[1]) })
    if (request.headers().authorization !== 'Bearer synthetic-token') return route.fulfill({ status: 401 })
    if (pathname === '/tewi/me') return route.fulfill({ json: { id: 'user', display_name: '测试' } })
    if (pathname === '/tewi/user/model-runtime') {
      polls++
      return route.fulfill({ json: runtime })
    }
    if (pathname === '/tewi/user/sessions') {
      return route.fulfill({ json: ['A', 'B'].map((id) => ({ id, title: id, updated_at: '2026-12-29' })) })
    }
    if (pathname.endsWith('/messages')) {
      if (request.method() === 'GET') return route.fulfill({ json: messages })
      sends.push(request.postDataJSON())
      return route.fulfill({ json: { user_message: { ...messages[0], id: `u${sends.length}` }, assistant_message: { ...messages[1], id: `m${sends.length}` } } })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('https://chat.test/tewi/')
  await expect(page.getByText('回复', { exact: true })).toBeVisible()
  await expect.poll(() => polls).toBeGreaterThan(0)
  return { runtime, sends, polls: () => polls }
}

async function send(page: Page) {
  await page.getByLabel('消息内容').fill('测试消息')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.getByLabel('消息内容')).toHaveValue('')
}

test('disabled runtime preserves legacy chat', async ({ page }) => {
  const { sends } = await openChat(page, false)
  await expect(page.getByLabel('模型模式')).toHaveCount(0)
  await expect(page.getByText('生成语音')).toHaveCount(0)
  await send(page)
  expect(sends).toHaveLength(1)
  expect(sends[0]).toMatchObject({ content: '测试消息', metadata: { client: 'web' } })
  expect((sends[0] as Record<string, unknown>).generation_id).toBeTruthy()
})

test('mode and explicit consent stay in the selected session and honor runtime changes', async ({ page }) => {
  const { runtime, sends, polls } = await openChat(page)
  const mode = page.getByLabel('模型模式')
  const consent = page.getByLabel('允许外部分析')
  await expect(mode).toHaveValue('LOCAL_ONLY')
  await mode.selectOption('HYBRID_AGENT')
  await expect(consent).not.toBeChecked()
  await consent.check()
  await page.locator('.session-item').filter({ hasText: 'B' }).click()
  await expect(mode).toHaveValue('LOCAL_ONLY')
  await page.locator('.session-item').filter({ hasText: 'A' }).click()
  await expect(consent).toBeChecked()
  await expect(page.getByRole('status')).toContainText('排队 2 · LLM LOADING')
  const before = polls()
  await page.route('**/sessions/A/messages', async (route) => {
    if (route.request().method() === 'POST') await expect.poll(polls).toBeGreaterThanOrEqual(before + 2)
    await route.fallback()
  })
  await send(page)
  expect(sends[0]).toMatchObject({ model_mode: 'HYBRID_AGENT', allow_external_analysis: true })
  runtime.external_analysis_allowed = false
  await page.getByText('刷新模型状态').click()
  await expect(consent).toBeDisabled()
  await expect(consent).not.toBeChecked()
  await send(page)
  expect(sends[1]).toMatchObject({ model_mode: 'HYBRID_AGENT', allow_external_analysis: false })
  await mode.selectOption('EXTERNAL_ONLY')
  await send(page)
  expect(sends[2]).toMatchObject({ model_mode: 'EXTERNAL_ONLY', allow_external_analysis: false })
})

test('reports refresh and speech errors, then cancels pending speech on session change', async ({ page }) => {
  await openChat(page)
  await page.route('**/model-runtime', (route) => route.fulfill({ status: 503, json: { detail: '暂时离线' } }), { times: 1 })
  await page.getByText('刷新模型状态').click()
  await expect(page.getByRole('alert')).toContainText('状态刷新失败：暂时离线')
  await page.route('**/speech', (route) => route.fulfill({ status: 503, json: { detail: '语音不可用' } }), { times: 1 })
  await page.getByText('生成语音').click()
  await expect(page.getByText('语音生成失败：语音不可用')).toBeVisible()
  const pending = page.waitForEvent('requestfailed', (request) => request.url().endsWith('/speech'))
  await page.route('**/speech', () => {})
  const started = page.waitForRequest('**/speech')
  await page.getByText('生成语音').click()
  await started
  await page.locator('.session-item').filter({ hasText: 'B' }).click()
  await pending
  await expect(page.getByText('生成语音')).toBeEnabled()
  await expect(page.locator('audio')).toHaveCount(0)
})

test('speech polls, allows manual playback on mobile and releases audio on session change', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = function () {
      this.dataset.attempted = 'yes'
      return Promise.reject(new DOMException('blocked', 'NotAllowedError'))
    }
  })
  const { runtime, polls } = await openChat(page)
  const before = polls()
  await page.route('**/sessions/A/messages/m/speech', async (route) => {
    expect(route.request().postData()).toBeNull()
    expect(route.request().method()).toBe('POST')
    runtime.models[0] = { ...runtime.models[0], state: 'READY', active_requests: 1 }
    await expect.poll(polls).toBeGreaterThanOrEqual(before + 2)
    await route.fulfill({
      contentType: 'application/json',
      json: {
        segments: [{ index: 0, audio_base64: 'UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQIAAACAgA==' }],
        count: 1,
      },
    })
  })
  await page.getByText('生成语音').click()
  await expect(page.getByText('语音生成中...')).toBeVisible()
  await expect(page.getByRole('status')).toContainText('READY 推理中')
  const audio = page.locator('audio[controls]')
  await expect(audio).toBeVisible()
  await expect(audio).toHaveAttribute('data-attempted', 'yes')
  await expect(page.getByText('未能自动播放，请手动播放')).toBeVisible()
  const url = await audio.getAttribute('src')
  expect(await page.evaluate((src) => fetch(src!).then((result) => result.ok), url)).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.locator('.session-item').filter({ hasText: 'B' }).click()
  await expect(page.getByText('回复', { exact: true })).toBeVisible()
  await expect(audio).toHaveCount(0)
  expect(await page.evaluate((src) => fetch(src!).then(() => false, () => true), url)).toBe(true)
})

test('speech plays segments in order and reports progress', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = function () {
      this.dataset.attempted = 'yes'
      return Promise.reject(new DOMException('blocked', 'NotAllowedError'))
    }
  })
  await openChat(page)
  await page.route('**/sessions/A/messages/m/speech', (route) => route.fulfill({
    contentType: 'application/json',
    json: {
      segments: [
        { index: 0, audio_base64: 'AA==' },
        { index: 1, audio_base64: 'AQ==' },
      ],
      count: 2,
    },
  }))
  await page.getByText('生成语音').click()
  await expect(page.getByText('语音进度：第 1 / 2 段')).toBeVisible()
  const audio = page.locator('audio[controls]')
  await expect(audio).toHaveAttribute('data-attempted', 'yes')
  const first = await audio.getAttribute('src')
  await audio.evaluate((element) => element.dispatchEvent(new Event('ended', { bubbles: true })))
  await expect(page.getByText('语音进度：第 2 / 2 段')).toBeVisible()
  await expect(audio).not.toHaveAttribute('src', first)
  await expect(audio).toHaveAttribute('data-attempted', 'yes')
})

test('stop speech pauses, resets multi-segment audio to segment 1, and replays cleanly', async ({ page }) => {
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = function () {
      this.dataset.playCount = String(Number(this.dataset.playCount || '0') + 1)
      this.dispatchEvent(new Event('play'))
      this.dispatchEvent(new Event('playing'))
      return Promise.resolve()
    }
    HTMLMediaElement.prototype.pause = function () {
      this.dataset.pauseCount = String(Number(this.dataset.pauseCount || '0') + 1)
    }
  })
  await openChat(page)
  await page.route('**/sessions/A/messages/m/speech', (route) => route.fulfill({
    contentType: 'application/json',
    json: {
      segments: [
        { index: 0, audio_base64: 'UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQIAAACAgA==' },
        { index: 1, audio_base64: 'UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQIAAACAgA==' },
      ],
      count: 2,
    },
  }))

  await page.getByText('生成语音').click()
  const audio = page.locator('audio[controls]')
  await expect(page.getByText('语音进度：第 1 / 2 段')).toBeVisible()
  const firstSrc = await audio.getAttribute('src')
  expect(firstSrc).toBeTruthy()

  // Advance to segment 2
  await audio.evaluate((element) => element.dispatchEvent(new Event('ended', { bubbles: true })))
  await expect(page.getByText('语音进度：第 2 / 2 段')).toBeVisible()
  const secondSrc = await audio.getAttribute('src')
  expect(secondSrc).not.toBe(firstSrc)

  // Click "停止语音" on segment 2 -> resets to segment 1, pauses, resets currentTime
  await page.getByRole('button', { name: '停止语音' }).click()
  await expect(page.getByText('语音进度：第 1 / 2 段')).toBeVisible()
  await expect(audio).toHaveAttribute('src', firstSrc!)
  expect(await audio.evaluate((element: HTMLAudioElement) => element.currentTime)).toBe(0)
  expect(Number(await audio.getAttribute('data-pause-count'))).toBeGreaterThanOrEqual(1)

  // A stray ended event while stopped must NOT auto-advance to segment 2
  await audio.evaluate((element) => element.dispatchEvent(new Event('ended', { bubbles: true })))
  await expect(page.getByText('语音进度：第 1 / 2 段')).toBeVisible()
  await expect(audio).toHaveAttribute('src', firstSrc!)

  // Repeated clicks on "停止语音" are safe and idempotent
  await page.getByRole('button', { name: '停止语音' }).click()
  await page.getByRole('button', { name: '停止语音' }).click()
  await expect(page.getByText('语音进度：第 1 / 2 段')).toBeVisible()

  // Replay from segment 1 resumes normal sequential progression to segment 2
  await audio.evaluate((element: HTMLAudioElement) => element.play())
  await audio.evaluate((element) => element.dispatchEvent(new Event('ended', { bubbles: true })))
  await expect(page.getByText('语音进度：第 2 / 2 段')).toBeVisible()
  await expect(audio).toHaveAttribute('src', secondSrc!)
})

test('stop generation cancels only the in-flight generation by its id', async ({ page }) => {
  await openChat(page)
  let release!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  let generationId: unknown
  const cancels: Array<Record<string, unknown>> = []

  await page.route('**/sessions/A/messages', async (route) => {
    if (route.request().method() !== 'POST') {
      return route.fallback()
    }
    const body = route.request().postDataJSON() as Record<string, unknown>
    generationId = body.generation_id
    await gate
    await route.fulfill({
      json: {
        user_message: { id: 'u2', role: 'user', content: '测试消息', trace_id: generationId },
        assistant_message: { id: 'm2', role: 'assistant', content: '回复', trace_id: generationId },
      },
    }).catch(() => {
      // Stopping aborts the send request; a late fulfillment is expected to fail.
    })
  })
  await page.route('**/messages/cancel', async (route) => {
    cancels.push(route.request().postDataJSON())
    await route.fulfill({ json: { session_id: 'A', generation_id: generationId, cancelled: true } })
  })

  await page.getByLabel('消息内容').fill('测试消息')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.getByRole('button', { name: '停止生成' })).toBeVisible()
  await page.getByRole('button', { name: '停止生成' }).click()
  await expect.poll(() => cancels.length).toBe(1)

  expect(typeof generationId).toBe('string')
  expect(generationId).toMatch(/^[0-9a-f-]{36}$/)
  expect(cancels[0]).toEqual({ generation_id: generationId })

  release()
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible()
})
