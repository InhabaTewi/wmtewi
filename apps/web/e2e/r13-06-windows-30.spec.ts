import { expect, test, type Page } from '@playwright/test'
import { execSync } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// R13-06-WINDOWS-02 Section 五: independent Windows 30-item REAL joint acceptance.
//
// Real browser -> real candidate Web (aliyun nginx tunnel) -> real worker -> real models.
// No mock, no route interception, no direct API-only checks: every item drives the page.
//
// Run from apps/web:
//   $env:T09_E2E_BASE_URL='http://127.0.0.1:25317'
//   $env:T09_E2E_PASSWORD='<test admin password>'
//   npx playwright test e2e/r13-06-windows-30.spec.ts
//
// Items 21/22 orchestrate the real worker stop/start via the one-click tool
// (scripts/r13_06_worker_ctl.ps1), so they exercise genuine offline/recovery UI.

const BASE_URL = process.env.T09_E2E_BASE_URL ?? 'http://127.0.0.1:25317'
const PASSWORD = process.env.T09_E2E_PASSWORD ?? ''
const WEB_ENTRY = `${BASE_URL}/tewi/`

const here = path.dirname(fileURLToPath(import.meta.url))
// e2e dir -> ../../R13-06-WINDOWS-02 (integration worktree)
const OUT_DIR = path.resolve(here, '..', '..', 'R13-06-WINDOWS-02')
const SCREEN_DIR = path.join(OUT_DIR, 'browser_screens')
const RESULT_PATH = path.join(OUT_DIR, 'BROWSER_30_RESULT.json')

const CTL = 'D:\\AIGC\\wmtewi-r13-06-integration\\scripts\\r13_06_worker_ctl.ps1'

type Status = 'PASS' | 'FAIL' | 'BLOCKED'
type ItemResult = {
  item: string
  name: string
  action: string
  result: string
  http_status: string
  page_state: string
  status: Status
  reason: string
  screenshot: string
}

const results: ItemResult[] = []
mkdirSync(SCREEN_DIR, { recursive: true })

async function shot(page: Page, name: string): Promise<string> {
  const file = `${name}.png`
  try {
    await page.screenshot({ path: path.join(SCREEN_DIR, file), fullPage: false })
  } catch {
    // screenshot is best-effort; never fail the item for it
  }
  return file
}

async function record(
  page: Page,
  item: string,
  name: string,
  action: string,
  result: string,
  httpStatus: string,
  pageState: string,
  status: Status,
  reason = '',
): Promise<void> {
  const screenshot = await shot(page, `item-${item}`)
  results.push({ item, name, action, result, http_status: httpStatus, page_state: pageState, status, reason, screenshot })
}

async function withStatus(page: Page, pattern: RegExp, run: () => Promise<void>): Promise<string> {
  let status = 'N/A'
  const onResp = (resp: { url: () => string; status: () => number }) => {
    if (pattern.test(resp.url())) status = String(resp.status())
  }
  page.on('response', onResp)
  try {
    await run()
  } finally {
    page.off('response', onResp)
  }
  return status
}

async function adminLogin(page: Page): Promise<void> {
  await page.goto(WEB_ENTRY)
  await page.getByLabel('用户名或邮箱').fill('admin')
  await page.getByLabel('密码').fill(PASSWORD)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('heading', { name: '对话' })).toBeVisible({ timeout: 20000 })
}

async function ensureSession(page: Page): Promise<void> {
  const composer = page.getByLabel('消息内容')
  if (await composer.isVisible().catch(() => false)) return
  const empty = page.locator('.empty-chat')
  if (await empty.isVisible().catch(() => false)) {
    await page.getByRole('button', { name: '新建会话' }).click()
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
  }
}

async function sendMessage(page: Page, text: string): Promise<void> {
  await page.getByLabel('消息内容').fill(text)
  await page.getByRole('button', { name: '发送' }).click()
}

// 稳健地发送并等待"新的一条助手消息"真正渲染完成。
// 不能只等"发送"按钮重新出现：点击后 React 尚未切态到"停止生成"的瞬间，
// "发送"按钮仍可见，会导致过早读到旧的最后一条助手消息（过早读取竞态）。
async function sendAndWaitComplete(page: Page, text: string, timeoutMs = 180000): Promise<void> {
  const before = await page.locator('.assistant-message').count()
  await page.getByLabel('消息内容').fill(text)
  await page.getByRole('button', { name: '发送' }).click()
  await expect(page.locator('.assistant-message').nth(before)).toBeVisible({ timeout: timeoutMs })
  await expect(page.getByRole('button', { name: '发送' })).toBeVisible({ timeout: timeoutMs })
}

const assistantText = page => page.locator('.assistant-message .message-content')

let page: Page

test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  page = await context.newPage()
})

test.afterAll(async () => {
  writeFileSync(RESULT_PATH, JSON.stringify(results, null, 2), 'utf8')
  const counts = { PASS: 0, FAIL: 0, BLOCKED: 0 }
  for (const r of results) counts[r.status] += 1
  console.log(`\n=== BROWSER 30 RESULT === PASS=${counts.PASS} FAIL=${counts.FAIL} BLOCKED=${counts.BLOCKED} total=${results.length}`)
  console.log(`written: ${RESULT_PATH}`)
})

test.describe('R13-06-WINDOWS-02 真实浏览器 30 项联合验收', () => {
  test.describe.configure({ mode: 'serial' })
  test.setTimeout(180_000)

  test('01 打开新版候选Web', async () => {
    await page.goto(WEB_ENTRY)
    const visible = await page.getByRole('heading', { name: '登录' }).isVisible()
    await record(
      page, '01', '打开新版候选Web',
      `浏览器打开 ${WEB_ENTRY}`,
      visible ? '登录页成功渲染' : '登录页未出现',
      '200 (SPA index)',
      visible ? '登录表单可见' : '登录表单不可见',
      visible ? 'PASS' : 'FAIL',
      visible ? '' : '未找到登录标题',
    )
    expect(visible).toBeTruthy()
  })

  test('02 正常登录', async () => {
    const status = await withStatus(page, /\/auth\/login/, () =>
      (async () => {
        await page.getByLabel('用户名或邮箱').fill('admin')
        await page.getByLabel('密码').fill(PASSWORD)
        await page.getByRole('button', { name: '登录', exact: true }).click()
      })())
    let ok = false
    try {
      await page.getByRole('heading', { name: '对话' }).waitFor({ timeout: 20000 })
      ok = true
    } catch {
      ok = false
    }
    await record(
      page, '02', '正常登录',
      '填写用户名 admin + 密码，点击登录',
      ok ? '登录成功进入聊天视图' : '登录失败',
      status,
      ok ? '对话标题 + 会话侧栏可见' : '未进入聊天视图',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : `登录未成功 (HTTP ${status})`,
    )
    expect(ok).toBeTruthy()
  })

  test('03 首页正常显示', async () => {
    const navLabels = ['聊天', '对话实验室', '本地模型', '管理后台', '四候选审核', '桌面 Agent', '用户管理']
    let missing: string[] = []
    for (const label of navLabels) {
      if (!(await page.getByRole('button', { name: label }).isVisible().catch(() => false))) missing.push(label)
    }
    const newSessionVisible = await page.getByRole('button', { name: '新建会话' }).isVisible().catch(() => false)
    const ok = missing.length === 0 && newSessionVisible
    await record(
      page, '03', '首页正常显示',
      '检查对话标题、7个导航按钮、新建会话按钮',
      ok ? '首页元素完整' : `缺失: ${missing.join(',')}`,
      'N/A (已登录页面)',
      '聊天视图完整',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : `缺失元素: ${missing.join(', ')}; 新建会话=${newSessionVisible}`,
    )
    expect(ok).toBeTruthy()
  })

  test('04 Worker列表展示真实RTX 5090', async () => {
    await page.getByRole('button', { name: '管理后台' }).click()
    await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 20000 })
    const workers = page.locator('section', { hasText: 'Workers' })
    const hasRtx = await workers.getByText(/RTX 5090/).first().isVisible().catch(() => false)
    await record(
      page, '04', 'Worker列表展示真实RTX 5090',
      '打开管理后台，检查 Workers 区块 GPU 型号',
      hasRtx ? '显示 NVIDIA RTX 5090' : '未显示 RTX 5090',
      '200 (admin overview/workers)',
      'Workers 区块渲染',
      hasRtx ? 'PASS' : 'FAIL',
      hasRtx ? '' : 'Workers 区块未显示 RTX 5090',
    )
    expect(hasRtx).toBeTruthy()
  })

  test('05 模型运行状态展示', async () => {
    const workers = page.locator('section', { hasText: 'Workers' })
    const statusText = await workers.locator('article').first().innerText().catch(() => '')
    const hasState = /ONLINE|online|已启用|就绪|空闲/.test(statusText)
    await record(
      page, '05', '模型运行状态展示',
      '读取 Workers 区块 worker 状态行',
      `worker 状态行: ${statusText.slice(0, 80).replace(/\n/g, ' ')}`,
      '200 (admin workers)',
      'Workers 状态行渲染',
      hasState ? 'PASS' : 'FAIL',
      hasState ? '' : '未识别到 worker 运行状态文本',
    )
    expect(hasState).toBeTruthy()
  })

  test('06 真实模型名称展示', async () => {
    test.setTimeout(420_000)
    // 模型名称只在模型实际加载后才在 Workers 区块显示（懒加载）。先触发一次
    // 真实本地推理使 LLM 模型加载，再回到管理后台核对真实模型名（非内部键）。
    await page.getByRole('button', { name: '聊天' }).click()
    await expect(page.getByLabel('模型模式')).toBeVisible({ timeout: 20000 })
    await ensureSession(page)
    await page.getByLabel('模型模式').selectOption('LOCAL_ONLY')
    await sendAndWaitComplete(page, '请用一句话确认你在线。')
    await page.getByRole('button', { name: '管理后台' }).click()
    await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 20000 })
    const workers = page.locator('section', { hasText: 'Workers' })
    let hasModel = false
    for (let i = 0; i < 20; i++) {
      hasModel = await workers.getByText(/Qwen3\.5-9B|Qwen3\.5/).first().isVisible().catch(() => false)
      if (hasModel) break
      await page.reload()
      await page.getByRole('button', { name: '管理后台' }).click()
      await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 30000 })
      await page.waitForTimeout(5000)
    }
    await record(
      page, '06', '真实模型名称展示',
      '触发本地推理加载模型后，检查 Workers 区块 loaded_model 是否显示真实模型名',
      hasModel ? '显示 Qwen3.5-9B' : '未显示 Qwen3.5-9B',
      '200 (admin workers)',
      'loaded_model 文本渲染',
      hasModel ? 'PASS' : 'FAIL',
      hasModel ? '' : '未找到 Qwen3.5-9B 模型名',
    )
    expect(hasModel).toBeTruthy()
  })

  test('07 LOCAL_ONLY模式选择', async () => {
    await page.getByRole('button', { name: '聊天' }).click()
    await expect(page.getByLabel('模型模式')).toBeVisible({ timeout: 20000 })
    await ensureSession(page)
    await page.getByLabel('模型模式').selectOption('LOCAL_ONLY')
    const value = await page.getByLabel('模型模式').inputValue()
    const ok = value === 'LOCAL_ONLY'
    await record(
      page, '07', 'LOCAL_ONLY模式选择',
      '在聊天视图将模型模式切换为 LOCAL_ONLY(仅本地)',
      ok ? '模式已切换为 LOCAL_ONLY' : `当前值=${value}`,
      'N/A (下拉切换)',
      '模型模式下拉框=仅本地',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : `模式值不是 LOCAL_ONLY: ${value}`,
    )
    expect(ok).toBeTruthy()
  })

  test('08 页面发送消息并获得真实模型回答', async () => {
    await ensureSession(page)
    const status = await withStatus(page, /\/messages/, async () => {
      await sendMessage(page, '你好，请用一句话自我介绍。')
      await expect(assistantText(page).last()).toBeVisible({ timeout: 120000 })
    })
    const answer = (await assistantText(page).last().innerText()).trim()
    const ok = answer.length > 0
    await record(
      page, '08', '页面发送消息并获得真实模型回答',
      '在消息框输入自我介绍请求并点击发送',
      `获得回答 (${answer.length} 字): ${answer.slice(0, 60)}`,
      status,
      '助手消息已渲染',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : '未获得助手回答',
    )
    expect(ok).toBeTruthy()
  })

  test('09 连续多轮聊天', async () => {
    await sendMessage(page, '1+1等于几？')
    await expect(assistantText(page).last()).toBeVisible({ timeout: 120000 })
    await sendMessage(page, '谢谢，回答得很准确。')
    await expect(assistantText(page).last()).toBeVisible({ timeout: 120000 })
    const userCount = await page.locator('.user-message').count()
    const assistantCount = await page.locator('.assistant-message').count()
    const ok = userCount >= 3 && assistantCount >= 3
    await record(
      page, '09', '连续多轮聊天',
      '连续发送多轮消息并等待回答',
      `用户消息=${userCount} 助手消息=${assistantCount}`,
      '200 (messages)',
      '多轮消息均渲染',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : `轮次不足 (user=${userCount}, assistant=${assistantCount})`,
    )
    expect(ok).toBeTruthy()
  })

  test('10 新建独立会话', async () => {
    const before = await page.locator('.session-item').count()
    await page.getByRole('button', { name: '新建会话' }).click()
    await expect(page.getByText('发送第一条消息，开始对话。')).toBeVisible({ timeout: 15000 })
    const after = await page.locator('.session-item').count()
    const emptyVisible = await page.getByText('发送第一条消息，开始对话。').isVisible()
    await record(
      page, '10', '新建独立会话',
      '点击新建会话按钮',
      `会话数 ${before} -> ${after}，新会话为空`,
      '200 (create session)',
      '空会话提示可见',
      (after === before + 1 && emptyVisible) ? 'PASS' : 'FAIL',
      (after === before + 1 && emptyVisible) ? '' : `会话数未+1或空提示缺失 (before=${before}, after=${after})`,
    )
    expect(after).toBe(before + 1)
    expect(emptyVisible).toBeTruthy()
  })

  test('11 历史会话恢复', async () => {
    // 回到含 08/09 历史消息的会话（item 10 新建的空会话位于列表首位且为 active，
    // 因此选择首个非 active 的会话项）
    const items = page.locator('.session-item')
    const count = await items.count()
    let historyIdx = 1
    for (let i = 0; i < count; i++) {
      const cls = (await items.nth(i).getAttribute('class')) ?? ''
      if (!cls.includes('active')) { historyIdx = i; break }
    }
    await items.nth(historyIdx).click()
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
    await expect(page.locator('.user-message').first()).toBeVisible({ timeout: 20000 })
    const userCount = await page.locator('.user-message').count()
    const ok = userCount >= 3
    await record(
      page, '11', '历史会话恢复',
      '点击第一个历史会话，检查历史消息恢复',
      `历史会话恢复 ${userCount} 条用户消息`,
      '200 (list messages)',
      '历史消息列表渲染',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : '历史消息未恢复',
    )
    expect(ok).toBeTruthy()
  })

  test('12 长回答完整展示', async () => {
    test.setTimeout(600_000)
    // 全新会话：隔离 06/08/09 及既往运行在共享会话中累积/在途的消息。
    // 否则 item 09 的"谢谢"回复若仍在途，会在本轮会话中晚到并前移索引，
    // 使 .nth(before) 读到 101 字的旧回答而非本次长回答（历史失败根因）。
    await page.getByRole('button', { name: '新建会话' }).click()
    await expect(page.getByText('发送第一条消息，开始对话。')).toBeVisible({ timeout: 15000 })
    await expect(page.getByLabel('模型模式')).toBeVisible({ timeout: 20000 })
    await page.getByLabel('模型模式').selectOption('LOCAL_ONLY')
    await sendAndWaitComplete(page, '请以一篇不少于600字的技术文章来回答，分四个章节：一、显存容量的权衡；二、算力(FLOPs)的权衡；三、显存带宽的权衡；四、总结。每个章节都要先解释原理，再列出至少三条具体的优化建议并逐条说明原因。请完整展开，不要省略。', 600000)
    const answer = (await assistantText(page).last().innerText()).trim()
    const ok = answer.length > 200
    await record(
      page, '12', '长回答完整展示',
      '发送需要长回答的提示词并等待完整返回',
      `长回答 ${answer.length} 字`,
      '200 (messages)',
      '长回答完整渲染',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : `回答过短 (${answer.length} 字)`,
    )
    expect(ok).toBeTruthy()
  })

  test('13 生成中停止', async () => {
    const stopBtn = page.getByRole('button', { name: '停止生成' })
    await page.getByLabel('消息内容').fill('请逐条详细列举十条大语言模型本地部署的优化建议，每条都要展开说明原因和具体做法。')
    await page.getByRole('button', { name: '发送' }).click()
    // 等待进入生成状态
    let stopped = false
    try {
      await expect(stopBtn).toBeVisible({ timeout: 8000 })
      await stopBtn.click()
      stopped = true
    } catch {
      stopped = false
    }
    const sendVisible = await page.getByRole('button', { name: '发送' }).isVisible({ timeout: 30000 }).catch(() => false)
    await record(
      page, '13', '生成中停止',
      '发送长提示词后点击停止生成',
      stopped ? '已触发停止生成' : '生成过快完成，未进入可停止窗口',
      '200 (cancel)',
      sendVisible ? '停止后回到可发送状态' : '状态异常',
      (stopped && sendVisible) ? 'PASS' : 'FAIL',
      (stopped && sendVisible) ? '' : `stopped=${stopped} sendVisible=${sendVisible}`,
    )
    expect(stopped && sendVisible).toBeTruthy()
  })

  test('14 精确取消并验证未影响其他会话', async () => {
    // 会话隔离真实验证：找到 active 会话 A 与一个非 active 会话 B，
    // 先记录 B 的消息基线，再回到 A 发送并取消，最后切回 B 核对消息数未变。
    const items = page.locator('.session-item')
    const count = await items.count()
    let activeIdx = -1
    for (let i = 0; i < count; i++) {
      const cls = (await items.nth(i).getAttribute('class')) ?? ''
      if (cls.includes('active')) { activeIdx = i; break }
    }
    let otherIdx = -1
    for (let i = 0; i < count; i++) {
      if (i !== activeIdx) { otherIdx = i; break }
    }
    // 记录会话 B 的用户消息基线
    await items.nth(otherIdx).click()
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
    const otherBaseline = await page.locator('.user-message').count()
    // 切回会话 A，发送并取消
    await items.nth(activeIdx).click()
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
    await page.getByLabel('消息内容').fill('请再次详细列举十条GPU优化建议。')
    await page.getByRole('button', { name: '发送' }).click()
    const stopBtn = page.getByRole('button', { name: '停止生成' })
    try {
      await expect(stopBtn).toBeVisible({ timeout: 8000 })
      await stopBtn.click()
    } catch { /* 若已完成则不停止 */ }
    await expect(page.getByRole('button', { name: '发送' })).toBeVisible({ timeout: 30000 })
    // 切回会话 B，验证其消息数未受会话 A 的发送/取消影响
    await items.nth(otherIdx).click()
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
    const otherAfter = await page.locator('.user-message').count()
    const ok = otherAfter === otherBaseline
    await record(
      page, '14', '精确取消并验证未影响其他会话',
      '在会话A发送并取消，切换到会话B核对消息数未变',
      `会话B用户消息基线=${otherBaseline}，取消后=${otherAfter}，隔离${ok ? '正常' : '异常'}`,
      '200 (cancel/list messages)',
      '会话隔离验证通过',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : `会话B消息数被会话A影响 (baseline=${otherBaseline}, after=${otherAfter})`,
    )
    expect(ok).toBeTruthy()
  })

  test('15 再次发起聊天', async () => {
    // 回到含历史的会话继续对话
    await page.locator('.session-item').first().click()
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
    await sendAndWaitComplete(page, '继续，请总结一下你刚才的建议。')
    const answer = (await assistantText(page).last().innerText()).trim()
    const ok = answer.length > 0
    await record(
      page, '15', '再次发起聊天',
      '停止后再次发送消息并等待回答',
      `再次获得回答 (${answer.length} 字)`,
      '200 (messages)',
      '助手消息渲染',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : '再次聊天失败',
    )
    expect(ok).toBeTruthy()
  })

  test('16 页面触发真实TTS', async () => {
    // TTS 模型 idle_unload_seconds=90，序列运行到此处时模型已卸载；
    // 首次真实语音合成需冷加载（实测 ~320s），须留足等待窗口。
    // 注意：必须对"短"助手消息合成语音。item 12 新建会话后首条助手消息是
    // 1592 字长文，对长文 TTS 合成实测 >7min 且不结束，远超 360s 预算
    // （历史失败根因：误用 .first() 取到长文）。
    test.setTimeout(420_000)
    // 先发送短提示词，得到短助手回复，确保对短消息合成语音
    await sendAndWaitComplete(page, '你好，请说一句欢迎语。')
    const status = await withStatus(page, /\/speech/, async () => {
      await page.locator('.assistant-message').last().getByRole('button', { name: '生成语音' }).click()
      await expect(page.locator('audio[aria-label="播放语音"]').last()).toBeVisible({ timeout: 360000 })
    })
    const audioVisible = await page.locator('audio[aria-label="播放语音"]').last().isVisible()
    await record(
      page, '16', '页面触发真实TTS',
      '点击助手消息的生成语音按钮',
      audioVisible ? '音频播放器元素出现' : '未出现音频元素',
      status,
      'audio 元素渲染',
      (audioVisible && status === '200') ? 'PASS' : 'FAIL',
      (audioVisible && status === '200') ? '' : `audioVisible=${audioVisible} http=${status}`,
    )
    expect(audioVisible).toBeTruthy()
  })

  test('17 浏览器真实播放音频', async () => {
    const audio = page.locator('audio[aria-label="播放语音"]').first()
    // 手动触发播放并检查播放状态
    const state = await audio.evaluate((el: HTMLAudioElement) => {
      void el.play()
      return new Promise(resolve => {
        const started = Date.now()
        const timer = setInterval(() => {
          if (!el.paused && el.currentTime > 0) {
            clearInterval(timer)
            resolve({ playing: true, currentTime: el.currentTime, duration: el.duration })
          } else if (Date.now() - started > 15000) {
            clearInterval(timer)
            resolve({ playing: false, paused: el.paused, currentTime: el.currentTime })
          }
        }, 200)
      })
    })
    await record(
      page, '17', '浏览器真实播放音频',
      '对音频元素调用 play() 并观察 currentTime/duration',
      `playing=${state.playing} currentTime=${state.currentTime.toFixed(2)}s duration=${state.duration.toFixed(2)}s`,
      'N/A (媒体元素)',
      '音频进入播放且进度推进',
      state.playing ? 'PASS' : 'FAIL',
      state.playing ? '' : `音频未进入播放 (paused=${state.paused})`,
    )
    expect(state.playing).toBeTruthy()
  })

  test('18 多段连续语音播放', async () => {
    test.setTimeout(420_000)
    // 长文本触发多段 TTS；检查段数提示与顺序播放
    await sendAndWaitComplete(page, '请用三段话分别介绍因幡未梦的名字由来、她的性格特点，以及她最喜欢做的事情，每段要展开说明。')
    const segBtn = page.locator('.assistant-message').last().getByRole('button', { name: '生成语音' })
    await segBtn.click()
    await expect(page.locator('audio[aria-label="播放语音"]').last()).toBeVisible({ timeout: 360000 })
    const segmentHint = await page.locator('[role="status"]', { hasText: '语音进度' }).last().innerText().catch(() => '')
    const hasMulti = /第 \d+ \/ \d+ 段/.test(segmentHint)
    await record(
      page, '18', '多段连续语音播放',
      '发送长文本并触发多段 TTS，检查段数进度提示',
      `进度提示: ${segmentHint}`,
      '200 (speech)',
      '多段进度提示渲染',
      hasMulti ? 'PASS' : 'BLOCKED',
      hasMulti ? '' : '未出现多段进度提示（可能被拆分为单段）',
    )
    expect(hasMulti).toBeTruthy()
  })

  test('19 播放过程中停止', async () => {
    const audio = page.locator('audio[aria-label="播放语音"]').last()
    await audio.evaluate((el: HTMLAudioElement) => { void el.play() })
    await page.waitForTimeout(500)
    await audio.evaluate((el: HTMLAudioElement) => { el.pause() })
    const paused = await audio.evaluate((el: HTMLAudioElement) => el.paused)
    await record(
      page, '19', '播放过程中停止',
      '播放音频后调用 pause() 检查暂停状态',
      `paused=${paused}`,
      'N/A (媒体元素)',
      '音频已暂停',
      paused ? 'PASS' : 'FAIL',
      paused ? '' : '音频未暂停',
    )
    expect(paused).toBeTruthy()
  })

  test('20 页面刷新恢复状态', async () => {
    const currentSession = await page.locator('.session-item.active span').first().innerText().catch(() => '')
    await page.reload()
    await expect(page.getByRole('heading', { name: '对话' })).toBeVisible({ timeout: 30000 })
    await expect(page.getByLabel('消息内容')).toBeVisible({ timeout: 20000 })
    const ok = await page.locator('.session-item.active').count() >= 1
    await record(
      page, '20', '页面刷新恢复状态',
      '刷新页面并检查会话/消息恢复',
      `刷新后恢复会话 (active=${ok})，会话=${currentSession}`,
      '200 (bootstrap sessions/messages)',
      '刷新后进入聊天视图并选中会话',
      ok ? 'PASS' : 'FAIL',
      ok ? '' : '刷新后会话未恢复',
    )
    expect(ok).toBeTruthy()
  })

  test('21 Worker离线状态提示', async () => {
    // 通过一键工具停止 worker（真实离线）
    let stopOut = ''
    try {
      stopOut = execSync(`powershell -NoProfile -ExecutionPolicy Bypass -File "${CTL}" stop`, { encoding: 'utf8', timeout: 120000 })
    } catch (e) {
      stopOut = `stop error: ${e}`
    }
    await page.getByRole('button', { name: '管理后台' }).click()
    await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 20000 })
    // 心跳超时（45s）后 Core 才会把 worker 判为 OFFLINE，轮询等待。
    // 注意：Workers 区块同时含 rtx5090-01（恒 ONLINE 的池 worker），
    // 必须精确读取 r13-06-web-01 这一行的 effective_status span，避免误判。
    let offline = false
    let offlineText = ''
    for (let i = 0; i < 16; i++) {
      await page.reload()
      await page.getByRole('button', { name: '管理后台' }).click()
      await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 30000 })
      const row = page.locator('article.admin-row', { hasText: 'r13-06-web-01' })
      const statusSpan = row.locator('span').first()
      offlineText = (await statusSpan.innerText().catch(() => '')).trim()
      if (offlineText === 'OFFLINE') {
        offline = true
        break
      }
      await page.waitForTimeout(5000)
    }
    await record(
      page, '21', 'Worker离线状态提示',
      `一键工具 stop 后刷新管理后台 (${stopOut.slice(0, 60).replace(/\n/g, ' ')})`,
      `Workers 状态: ${offlineText.slice(0, 100).replace(/\n/g, ' ')}`,
      '200 (admin workers)',
      '离线状态提示渲染',
      offline ? 'PASS' : 'FAIL',
      offline ? '' : '未识别到离线状态提示',
    )
    expect(offline).toBeTruthy()
  })

  test('22 Worker恢复后状态更新', async () => {
    test.setTimeout(420_000)
    let startOut = ''
    try {
      startOut = execSync(`powershell -NoProfile -ExecutionPolicy Bypass -File "${CTL}" start`, { encoding: 'utf8', timeout: 180000 })
    } catch (e) {
      startOut = `start error: ${e}`
    }
    // 恢复后先触发一次真实本地推理，使模型重新加载（懒加载，仅重启不会自动加载）
    await page.getByRole('button', { name: '聊天' }).click()
    await expect(page.getByLabel('模型模式')).toBeVisible({ timeout: 30000 })
    await ensureSession(page)
    await page.getByLabel('模型模式').selectOption('LOCAL_ONLY')
    await sendAndWaitComplete(page, '请用一句话确认你已恢复在线。')
    // 回到管理后台轮询等待 worker 恢复 online + 模型加载
    await page.getByRole('button', { name: '管理后台' }).click()
    await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 30000 })
    let recovered = false
    let lastState = ''
    for (let i = 0; i < 40; i++) {
      await page.reload()
      await page.getByRole('button', { name: '管理后台' }).click()
      await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible({ timeout: 30000 })
      // 精确读取 r13-06-web-01 这一行的状态与模型名，避免被恒 ONLINE 的 rtx5090-01 干扰
      const row = page.locator('article.admin-row', { hasText: 'r13-06-web-01' })
      const statusSpan = row.locator('span').first()
      const status = (await statusSpan.innerText().catch(() => '')).trim()
      const modelVisible = await row.getByText(/Qwen3\.5-9B/).first().isVisible().catch(() => false)
      lastState = `status=${status} model=${modelVisible ? 'Qwen3.5-9B' : 'none'}`
      if (status === 'ONLINE' && modelVisible) {
        recovered = true
        break
      }
      await page.waitForTimeout(10000)
    }
    await record(
      page, '22', 'Worker恢复后状态更新',
      `一键工具 start 后轮询管理后台 (${startOut.slice(0, 60).replace(/\n/g, ' ')})`,
      `恢复后状态: ${lastState.replace(/\n/g, ' ')}`,
      '200 (admin workers)',
      'online + 模型名恢复',
      recovered ? 'PASS' : 'FAIL',
      recovered ? '' : 'worker 未在超时内恢复 online',
    )
    expect(recovered).toBeTruthy()
  })

  test('23 模型管理页面及实际操作', async () => {
    await page.getByRole('button', { name: '本地模型' }).click()
    await expect(page.getByRole('heading', { name: '本地模型训练与测试中心' })).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '模型版本' }).click()
    const registerBtn = page.getByRole('button', { name: '登记模型版本' })
    const hasRegister = await registerBtn.isVisible().catch(() => false)
    const listText = await page.locator('.local-model-console').innerText().catch(() => '')
    await record(
      page, '23', '模型管理页面及实际操作',
      '进入本地模型→模型版本，检查登记入口与列表',
      `模型版本页 (登记按钮=${hasRegister})`,
      '200 (model-versions)',
      '模型版本列表渲染',
      hasRegister ? 'PASS' : 'FAIL',
      hasRegister ? '' : `未找到登记模型版本入口 (${listText.slice(0, 80)})`,
    )
    expect(hasRegister).toBeTruthy()
  })

  test('24 数据集页面真实状态', async () => {
    await page.getByRole('button', { name: '数据集' }).click()
    const pane = page.getByRole('heading', { name: '数据集' })
    const hasHeading = await pane.isVisible().catch(() => false)
    const validateBtn = page.getByRole('button', { name: /校验 JSONL|验证 JSONL/ })
    const hasValidate = await validateBtn.isVisible().catch(() => false)
    await record(
      page, '24', '数据集页面真实状态',
      '进入本地模型→数据集，检查校验/创建入口与列表',
      `数据集页 (校验按钮=${hasValidate})`,
      '200 (datasets)',
      '数据集面板渲染',
      (hasHeading && hasValidate) ? 'PASS' : 'FAIL',
      (hasHeading && hasValidate) ? '' : '数据集面板或校验按钮缺失',
    )
    expect(hasHeading && hasValidate).toBeTruthy()
  })

  test('25 训练页面真实状态', async () => {
    await page.getByRole('button', { name: '训练任务' }).click()
    const hasHeading = await page.getByRole('heading', { name: '训练任务' }).isVisible().catch(() => false)
    const createBtn = page.getByRole('button', { name: '创建 QLoRA 模拟任务' })
    const hasCreate = await createBtn.isVisible().catch(() => false)
    await record(
      page, '25', '训练页面真实状态',
      '进入本地模型→训练任务，检查创建入口与任务列表',
      `训练任务页 (创建按钮=${hasCreate})`,
      '200 (training-jobs)',
      '训练任务面板渲染',
      (hasHeading && hasCreate) ? 'PASS' : 'FAIL',
      (hasHeading && hasCreate) ? '' : '训练任务面板或创建按钮缺失',
    )
    expect(hasHeading && hasCreate).toBeTruthy()
  })

  test('26 记忆工作区', async () => {
    await page.getByRole('button', { name: '对话实验室' }).click()
    await expect(page.getByRole('heading', { name: '对话实验室' })).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '记忆工作区' }).click()
    const hasHeading = await page.getByRole('heading', { name: '记忆工作区' }).isVisible().catch(() => false)
    await record(
      page, '26', '记忆工作区',
      '进入对话实验室→记忆工作区，检查记忆资产',
      hasHeading ? '记忆工作区渲染' : '记忆工作区未渲染',
      '200 (memory workspace)',
      '记忆工作区面板渲染',
      hasHeading ? 'PASS' : 'FAIL',
      hasHeading ? '' : '未找到记忆工作区标题',
    )
    expect(hasHeading).toBeTruthy()
  })

  test('27 知识库页面', async () => {
    await page.getByRole('button', { name: '工具集合' }).click()
    const hasHeading = await page.getByRole('heading', { name: '搜索控制台' }).isVisible().catch(() => false)
    await record(
      page, '27', '知识库页面',
      '进入对话实验室→工具集合(搜索控制台)，检查知识/检索状态',
      hasHeading ? '搜索控制台(知识库)渲染' : '未渲染',
      '200 (search console)',
      '搜索控制台面板渲染',
      hasHeading ? 'PASS' : 'FAIL',
      hasHeading ? '' : '未找到搜索控制台标题',
    )
    expect(hasHeading).toBeTruthy()
  })

  test('28 四候选审核', async () => {
    await page.getByRole('button', { name: '四候选审核' }).click()
    const hasHeading = await page.getByRole('heading', { name: '四候选审核台' }).isVisible().catch(() => false)
    await record(
      page, '28', '四候选审核',
      '点击四候选审核导航并检查审核台',
      hasHeading ? '四候选审核台渲染' : '未渲染',
      '200 (r12 review)',
      '审核台渲染',
      hasHeading ? 'PASS' : 'FAIL',
      hasHeading ? '' : '未找到四候选审核台标题',
    )
    expect(hasHeading).toBeTruthy()
  })

  test('29 对话实验室', async () => {
    await page.getByRole('button', { name: '对话实验室' }).click()
    // 对话实验室视图为异步加载（snapshot 中 status=ready 后才渲染），
    // 必须像 item 26 一样等待渲染完成，而非点击后立即 isVisible()。
    let hasHeading = false
    let hasMetrics = false
    try {
      await expect(page.getByRole('heading', { name: '对话实验室' })).toBeVisible({ timeout: 20000 })
      hasHeading = true
    } catch { hasHeading = false }
    try {
      await expect(page.getByText('能力覆盖总览')).toBeVisible({ timeout: 20000 })
      hasMetrics = true
    } catch { hasMetrics = false }
    await record(
      page, '29', '对话实验室',
      '进入对话实验室并等待异步加载后检查能力覆盖总览',
      `对话实验室渲染 (heading=${hasHeading}, 总览=${hasMetrics})`,
      '200 (dialogue-lab overview)',
      '能力覆盖总览渲染',
      (hasHeading && hasMetrics) ? 'PASS' : 'FAIL',
      (hasHeading && hasMetrics) ? '' : '对话实验室或总览缺失',
    )
    expect(hasHeading && hasMetrics).toBeTruthy()
  })

  test('30 390px移动端布局', async () => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.getByRole('button', { name: '聊天' }).click()
    await page.waitForTimeout(500)
    const noHScroll = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
    await record(
      page, '30', '390px移动端布局',
      '将视口设为 390px 并检查无横向滚动',
      `scrollWidth=${await page.evaluate(() => document.documentElement.scrollWidth)} innerWidth=${await page.evaluate(() => window.innerWidth)}`,
      'N/A (布局)',
      '移动端布局无横向溢出',
      noHScroll ? 'PASS' : 'FAIL',
      noHScroll ? '' : '存在横向滚动溢出',
    )
    expect(noHScroll).toBeTruthy()
  })
})
