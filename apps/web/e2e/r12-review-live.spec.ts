import { writeFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

const apiUrl = process.env.R12_REVIEW_API_URL ?? 'http://127.0.0.1:8009'
const browserUrl = process.env.T09_E2E_BASE_URL ?? 'http://127.0.0.1:5174'

test.skip(
  !process.env.R12_REVIEW_E2E_EVIDENCE,
  'Requires the isolated synthetic review API and explicit evidence output path',
)

test('real browser review, synthetic Outbox receipt, proactive review, and mobile layout', async ({ page }) => {
  const adminToken = process.env.R12_REVIEW_ADMIN_TOKEN
  const channelToken = process.env.R12_REVIEW_CHANNEL_TOKEN
  if (!adminToken || !channelToken) {
    throw new Error('R12_REVIEW_ADMIN_TOKEN and R12_REVIEW_CHANNEL_TOKEN must be provided')
  }
  const adminHeaders = { Authorization: `Bearer ${adminToken}` }
  const channelHeaders = { Authorization: `Bearer ${channelToken}` }
  const httpEvidence: Array<{ method: string; path: string; status: number }> = []
  const messageId = Date.now()
  const connectionIdentity = `synthetic-qq-isolated-${messageId}`
  const proactiveIntent = `合成主动发言意图，仅用于人工审核演练 ${messageId}。`
  const ingestResponse = await page.request.post(`${apiUrl}/channels/qq/review/events`, {
    headers: channelHeaders,
    data: {
      connection_identity: connectionIdentity,
      event: {
        post_type: 'message',
        self_id: 90001,
        message_type: 'group',
        user_id: 6101,
        group_id: 6201,
        message_id: messageId,
        message: '我在整理资料，想记下青空研究站的测试编号；请用一句自然的话告诉我编号并带上依据。',
        raw_message: '我在整理资料，想记下青空研究站的测试编号；请用一句自然的话告诉我编号并带上依据。',
        time: Math.floor(Date.now() / 1000),
      },
    },
  })
  expect(ingestResponse.status()).toBe(202)
  const ingested = await ingestResponse.json() as {
    action: string
    review_event_id: string
    status: string
  }
  expect(ingested.review_event_id).toBeTruthy()
  const eventResponse = await page.request.get(`${apiUrl}/admin/r12/reviews/${ingested.review_event_id}`, {
    headers: adminHeaders,
  })
  expect(eventResponse.status()).toBe(200)
  const eventBeforeReview = await eventResponse.json() as {
    candidates: Array<{ id: string; display_order: number; content: string }>
    context_snapshot: Record<string, unknown>
  }
  expect(eventBeforeReview.candidates).toHaveLength(4)
  const selectedCandidate = eventBeforeReview.candidates[1]
  if (!selectedCandidate) throw new Error('Second synthetic candidate is missing')
  httpEvidence.push({ method: 'POST', path: '/channels/qq/review/events', status: ingestResponse.status() })
  httpEvidence.push({ method: 'GET', path: `/admin/r12/reviews/${ingested.review_event_id}`, status: eventResponse.status() })
  page.on('response', (response) => {
    const url = new URL(response.url())
    if (url.pathname.startsWith('/tewi/') && !url.pathname.includes('/src/')) {
      httpEvidence.push({
        method: response.request().method(),
        path: url.pathname.replace('/tewi', ''),
        status: response.status(),
      })
    }
  })
  page.on('dialog', (dialog) => dialog.accept())
  await page.addInitScript((token) => {
    localStorage.setItem('inaba.web.access_token', token)
  }, adminToken)
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto(`${browserUrl}/tewi/#/admin/r12-review`)
  await expect(page.getByRole('heading', { name: '四候选审核台' })).toBeVisible()
  await expect(page.locator('.r12-candidate')).toHaveCount(4)

  await page.getByText('查看冻结上下文').click()
  await expect(page.locator('.r12-context pre')).toContainText('合成记忆：A 偏好简洁回答。')
  await expect(page.locator('.r12-context pre')).toContainText('AZ-7314')

  await page.getByRole('radio').nth(1).check()
  const editedReply = '合成最终回复，采用人工确认的编辑文本。'
  await page.getByLabel('基于所选候选编辑').fill(editedReply)
  await expect.poll(() => page.evaluate((expected) => Object.keys(localStorage).some((key) => {
    if (!key.startsWith('inaba.r12.review.draft:')) return false
    try {
      return JSON.parse(localStorage.getItem(key) ?? '{}').editedText === expected
    } catch {
      return false
    }
  }), editedReply)).toBe(true)
  await page.reload()
  await expect(page.getByRole('radio').nth(1)).toBeChecked()
  await expect(page.getByLabel('基于所选候选编辑')).toHaveValue(editedReply)
  await page.getByRole('button', { name: '最终确认编辑稿' }).click()
  await expect(page.locator('.r12-outbox-status')).toContainText('pending')
  const decisionResponse = await page.request.get(`${apiUrl}/admin/r12/reviews/${ingested.review_event_id}`, {
    headers: adminHeaders,
  })
  expect(decisionResponse.status()).toBe(200)
  const decidedEvent = await decisionResponse.json() as {
    status: string
    decision: { candidate_id: string; decision_kind: string; final_text: string; send_requested: boolean }
    outbox: { status: string }
  }
  expect(decidedEvent.status).toBe('decided')
  expect(decidedEvent.decision.candidate_id).toBe(selectedCandidate.id)
  expect(decidedEvent.decision.decision_kind).toBe('edited')
  expect(decidedEvent.decision.final_text).toBe(editedReply)
  expect(decidedEvent.decision.send_requested).toBe(true)
  expect(decidedEvent.outbox.status).toBe('pending')
  httpEvidence.push({ method: 'GET', path: `/admin/r12/reviews/${ingested.review_event_id}`, status: decisionResponse.status() })

  const claimResponse = await page.request.post(`${apiUrl}/channels/qq/review/outbox/claim`, {
    headers: channelHeaders,
    data: { connection_identity: connectionIdentity, limit: 20 },
  })
  expect(claimResponse.status()).toBe(200)
  httpEvidence.push({ method: 'POST', path: '/channels/qq/review/outbox/claim', status: claimResponse.status() })
  const claimed = await claimResponse.json() as {
    items: Array<{ id: string; message_class: string; status: string; content: string }>
  }
  const sendItem = claimed.items.find((item) => item.message_class === 'normal')
  if (!sendItem) throw new Error('No synthetic normal Outbox item was claimed')
  const syntheticMessageId = `synthetic-browser-message-${sendItem.id}`
  const eventWhileSendingResponse = await page.request.get(
    `${apiUrl}/admin/r12/reviews/${ingested.review_event_id}`,
    { headers: adminHeaders },
  )
  expect(eventWhileSendingResponse.status()).toBe(200)
  const eventWhileSending = await eventWhileSendingResponse.json() as { outbox: { status: string } }
  expect(eventWhileSending.outbox.status).toBe('sending')
  httpEvidence.push({
    method: 'GET',
    path: `/admin/r12/reviews/${ingested.review_event_id}`,
    status: eventWhileSendingResponse.status(),
  })

  const resultResponse = await page.request.post(`${apiUrl}/channels/qq/review/outbox/${sendItem.id}/result`, {
    headers: channelHeaders,
    data: {
      connection_identity: connectionIdentity,
      outcome: 'sent',
      message_id: syntheticMessageId,
    },
  })
  expect(resultResponse.status()).toBe(200)
  httpEvidence.push({
    method: 'POST',
    path: `/channels/qq/review/outbox/${sendItem.id}/result`,
    status: resultResponse.status(),
  })
  const sentOutbox = await resultResponse.json() as { external_message_id: string }
  expect(sentOutbox.external_message_id).toBe(syntheticMessageId)
  const eventAfterSendResponse = await page.request.get(
    `${apiUrl}/admin/r12/reviews/${ingested.review_event_id}`,
    { headers: adminHeaders },
  )
  expect(eventAfterSendResponse.status()).toBe(200)
  const eventAfterSend = await eventAfterSendResponse.json() as {
    outbox: { status: string; external_message_id: string }
  }
  expect(eventAfterSend.outbox.status).toBe('sent')
  expect(eventAfterSend.outbox.external_message_id).toBe(syntheticMessageId)
  httpEvidence.push({
    method: 'GET',
    path: `/admin/r12/reviews/${ingested.review_event_id}`,
    status: eventAfterSendResponse.status(),
  })

  await page.reload()
  await expect(page.locator('.r12-outbox-status')).toContainText('sent')
  await expect(page.locator('.r12-outbox-status')).toContainText(syntheticMessageId)
  await expect(page.getByLabel('基于所选候选编辑')).toHaveValue('')

  await page.getByLabel('稳定连接身份').nth(1).fill(connectionIdentity)
  await page.getByLabel('目标 ID').fill('synthetic-group')
  await page.getByLabel('发言意图').fill(proactiveIntent)
  await page.getByRole('button', { name: '创建审核任务' }).click()
  await expect(page.locator('.r12-alert[role="status"]')).toContainText(
    '主动发言审核任务已创建',
    { timeout: 120_000 },
  )
  const proactiveTask = page.locator('.r12-task').filter({ hasText: proactiveIntent })
  await expect(proactiveTask).toBeVisible()
  await proactiveTask.click()
  await expect(page.locator('.r12-detail')).toContainText('主动发言意图')

  const reviewResponse = await page.request.get(`${apiUrl}/admin/r12/reviews`, {
    headers: adminHeaders,
  })
  expect(reviewResponse.status()).toBe(200)
  httpEvidence.push({ method: 'GET', path: '/admin/r12/reviews', status: reviewResponse.status() })
  const events = await reviewResponse.json() as Array<{
    id: string
    is_proactive: boolean
    proactive_intent: string | null
    outbox: unknown
  }>
  const proactiveEvent = events.find((event) => (
    event.is_proactive && event.proactive_intent === proactiveIntent
  ))
  if (!proactiveEvent) throw new Error('Synthetic proactive review was not listed')
  expect(proactiveEvent.outbox).toBeNull()
  const proactiveDetailResponse = await page.request.get(
    `${apiUrl}/admin/r12/reviews/${proactiveEvent.id}`,
    { headers: adminHeaders },
  )
  expect(proactiveDetailResponse.status()).toBe(200)
  const proactiveDetail = await proactiveDetailResponse.json() as {
    is_proactive: boolean
    status: string
    candidates: Array<{ id: string; is_valid: boolean }>
    outbox: { status: string } | null
  }
  expect(proactiveDetail.is_proactive).toBe(true)
  expect(proactiveDetail.status).toBe('review_pending')
  expect(proactiveDetail.outbox).toBeNull()
  expect(proactiveDetail.candidates).toHaveLength(4)
  expect(proactiveDetail.candidates.every((candidate) => candidate.is_valid)).toBe(true)
  httpEvidence.push({
    method: 'GET',
    path: `/admin/r12/reviews/${proactiveEvent.id}`,
    status: proactiveDetailResponse.status(),
  })

  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.locator('.r12-candidate')).toHaveCount(4)
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.getByRole('radio').nth(1).check()
  const mobileEditedReply = '移动端合成审核：人工选择并编辑后的草稿。'
  await page.getByLabel('基于所选候选编辑').fill(mobileEditedReply)
  await page.reload()
  await expect(page.getByLabel('基于所选候选编辑')).toHaveValue(mobileEditedReply)
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.getByRole('button', { name: '最终确认编辑稿' }).click()
  await expect(page.locator('.r12-outbox-status')).toContainText('pending', { timeout: 120_000 })
  const mobileDecisionResponse = await page.request.get(
    `${apiUrl}/admin/r12/reviews/${proactiveEvent.id}`,
    { headers: adminHeaders },
  )
  expect(mobileDecisionResponse.status()).toBe(200)
  const mobileDecidedEvent = await mobileDecisionResponse.json() as {
    decision: { decision_kind: string; final_text: string; send_requested: boolean }
    outbox: { status: string } | null
  }
  expect(mobileDecidedEvent.decision.decision_kind).toBe('edited')
  expect(mobileDecidedEvent.decision.final_text).toBe(mobileEditedReply)
  expect(mobileDecidedEvent.decision.send_requested).toBe(true)
  expect(mobileDecidedEvent.outbox?.status).toBe('pending')
  httpEvidence.push({
    method: 'GET',
    path: `/admin/r12/reviews/${proactiveEvent.id}`,
    status: mobileDecisionResponse.status(),
  })
  const evidencePath = process.env.R12_REVIEW_E2E_EVIDENCE
  if (!evidencePath) throw new Error('R12_REVIEW_E2E_EVIDENCE must point to a synthetic evidence file')
  writeFileSync(evidencePath, `${JSON.stringify({
    browser: 'Chromium',
    viewport_widths: [1280, 390],
    candidate_count: 4,
    connection_identity: connectionIdentity,
    synthetic_ingest_message_id: messageId,
    ingest_response: ingested,
    review_event_id: ingested.review_event_id,
    candidates: eventBeforeReview.candidates,
    frozen_context: eventBeforeReview.context_snapshot,
    selected_candidate_id: selectedCandidate.id,
    selected_display_order: selectedCandidate.display_order,
    decision_response: decidedEvent,
    decision_kind: decidedEvent.decision.decision_kind,
    decision_final_text: decidedEvent.decision.final_text,
    outbox_item_id: sendItem.id,
    outbox_claim_response: sendItem,
    synthetic_transport_message_id: sentOutbox.external_message_id,
    outbox_result_response: sentOutbox,
    proactive_event_id: proactiveEvent.id,
    proactive_response: proactiveDetail,
    proactive_review_has_no_outbox: proactiveEvent.outbox === null,
    mobile_review_decision: mobileDecidedEvent,
    mobile_edited_text: mobileEditedReply,
    outbox_status_after_claim: eventWhileSending.outbox.status,
    outbox_status_after_result: eventAfterSend.outbox.status,
    http: httpEvidence,
  }, null, 2)}\n`, 'utf8')
})
