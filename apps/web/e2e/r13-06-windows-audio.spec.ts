import { expect, test, type Locator, type Page } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// R13-06-WINDOWS-02 Section 六: browser REAL voice playback acceptance.
//
// 9 phases A-I + 8 test cases, driven by real browser media events
// (play/pause/ended), currentTime, duration, WAV header analysis.
// Keeps real generated audio samples for later human listening.
// Separately records: (1) browser-chain verification (automated) and
// (2) human listening (left for user, sample file referenced).
//
// Run from apps/web:
//   $env:T09_E2E_BASE_URL='http://127.0.0.1:25317'
//   $env:T09_E2E_PASSWORD='<test admin password>'
//   npx playwright test e2e/r13-06-windows-audio.spec.ts

const BASE_URL = process.env.T09_E2E_BASE_URL ?? 'http://127.0.0.1:25317'
const PASSWORD = process.env.T09_E2E_PASSWORD ?? ''
const WEB_ENTRY = `${BASE_URL}/tewi/`

const here = path.dirname(fileURLToPath(import.meta.url))
const OUT_DIR = path.resolve(here, '..', '..', 'R13-06-WINDOWS-02')
const AUDIO_DIR = path.join(OUT_DIR, 'audio_samples')
const RESULT_PATH = path.join(OUT_DIR, 'BROWSER_AUDIO_RESULT.json')

mkdirSync(AUDIO_DIR, { recursive: true })

// Allow autoplay without user gesture for reliable automation; the app's own
// fallback hint ("未能自动播放，请手动播放") is still checked separately below.
test.use({ launchOptions: { args: ['--autoplay-policy=no-user-gesture-required'] } })

type PhaseResult = Record<string, string>
type CaseResult = {
  case: string
  kind: string
  text: string
  input_text_len: number
  assistant_text_len: number
  assistant_preview: string
  llm_wall_ms: number
  phases: PhaseResult
  sample_file: string
  sample_size_bytes: number
  wav: Record<string, string | number>
  // TTS performance metrics (Chapter 17)
  synth_wall_ms: number
  first_segment_return_ms: number
  first_playable_ms: number
  segments: number
  audio_duration_total_s: number
  segment_durations_s: number[]
  browser_played_s: number
  playback_first_segment_s: number
  playback_completed: boolean
  abnormal_interrupt: boolean
  no_duplicate_overlap: boolean
  stop_response_ms: number
  rtf: number | null
  verify_duration_ms: number
  error_message: string
  browser_chain: string
  human_listening: string
}

const results: CaseResult[] = []
let warmup: {
  status: string
  cold_wall_ms: number
  llm_wall_ms: number
  assistant_text_len: number
  audio_duration_s: number
  segments: number
} | null = null

function wavInfo(buf: Buffer): Record<string, string | number> {
  try {
    if (buf.toString('ascii', 0, 4) !== 'RIFF' || buf.toString('ascii', 8, 12) !== 'WAVE') {
      return { error: 'not a RIFF/WAVE' }
    }
    const channels = buf.readUInt16LE(22)
    const sampleRate = buf.readUInt32LE(24)
    const bits = buf.readUInt16LE(34)
    // locate 'data' chunk
    let off = 12
    let dataSize = 0
    while (off + 8 <= buf.length) {
      const id = buf.toString('ascii', off, off + 4)
      const size = buf.readUInt32LE(off + 4)
      if (id === 'data') {
        dataSize = size
        break
      }
      off += 8 + size + (size % 2)
    }
    const frames = dataSize / (channels * (bits / 8))
    return { channels, sample_rate: sampleRate, bits_per_sample: bits, data_size: dataSize, frames, duration_s: Number((frames / sampleRate).toFixed(3)) }
  } catch (e) {
    return { error: String(e) }
  }
}

let page: Page

async function adminLogin(p: Page): Promise<void> {
  await p.goto(WEB_ENTRY)
  await p.getByLabel('用户名或邮箱').fill('admin')
  await p.getByLabel('密码').fill(PASSWORD)
  await p.getByRole('button', { name: '登录', exact: true }).click()
  await expect(p.getByRole('heading', { name: '对话' })).toBeVisible({ timeout: 20000 })
}

async function startFreshSession(p: Page): Promise<void> {
  await p.getByRole('button', { name: '新建会话' }).click()
  await expect(p.getByLabel('消息内容')).toBeVisible({ timeout: 15000 })
  await expect(p.locator('.assistant-message')).toHaveCount(0, { timeout: 10000 })
}

async function send(p: Page, text: string): Promise<{ llmWallMs: number; assistantText: string }> {
  const prevCount = await p.locator('.assistant-message .message-content').count()
  const t0 = Date.now()
  await p.getByLabel('消息内容').fill(text)
  await p.getByRole('button', { name: '发送' }).click()
  await expect(p.locator('.assistant-message .message-content')).toHaveCount(prevCount + 1, { timeout: 180000 })
  const msg = p.locator('.assistant-message .message-content').last()
  await expect(msg).toBeVisible({ timeout: 30000 })
  const assistantText = (await msg.innerText()).trim()
  return { llmWallMs: Date.now() - t0, assistantText }
}

async function generateSpeechForLast(p: Page): Promise<{ status: string; wallMs: number; segmentsReturned: number }> {
  // capture /speech HTTP status + wall-clock time from click to audio element visible.
  // Because /speech is a single blocking JSON endpoint returning all segments at once,
  // first_segment_return_ms == full synth_wall_ms under current architecture.
  let status = 'N/A'
  let segmentsReturned = 0
  const onResp = async (resp: { url: () => string; status: () => number; json: () => Promise<unknown> }) => {
    if (/\/speech(\?|$)/.test(resp.url())) {
      status = String(resp.status())
      if (resp.status() === 200) {
        try {
          const body = (await resp.json()) as { segments?: unknown[] }
          if (Array.isArray(body?.segments)) segmentsReturned = body.segments.length
        } catch {
          // ignore body parse failure; DOM capture still verifies audio
        }
      }
    }
  }
  p.on('response', onResp)
  const t0 = Date.now()
  try {
    await p.locator('.assistant-message').last().getByRole('button', { name: '生成语音' }).click()
    await expect(p.locator('audio[aria-label="播放语音"]').last()).toBeVisible({ timeout: 900000 })
  } finally {
    p.off('response', onResp)
  }
  return { status, wallMs: Date.now() - t0, segmentsReturned }
}

// Verifies the full ordered multi-segment playback chain (requirement #1):
//  - each segment's hint index advances exactly 1 -> 2 -> ... -> N (no omission/overlap)
//  - the first segment plays to natural `ended` (no truncation of real playback)
//  - each segment's blob is captured and its WAV header is parsed (duration/size) to
//    prove every returned segment is a complete, non-truncated WAV.
async function verifyOrderedPlayback(
  p: Page,
  audio: Locator,
): Promise<{
  segments: number
  hint_sequence: string[]
  segment_durations_s: number[]
  segment_sizes: number[]
  final_hint: string
  playback_first_segment_s: number
}> {
  const hintLoc = p.locator('[role="status"]', { hasText: '语音进度' }).last()
  const hint0 = (await hintLoc.innerText().catch(() => '')).trim()
  const m = hint0.match(/第\s*(\d+)\s*\/\s*(\d+)\s*段/)
  if (!m) {
    return {
      segments: 0,
      hint_sequence: [hint0],
      segment_durations_s: [],
      segment_sizes: [],
      final_hint: hint0,
      playback_first_segment_s: 0,
    }
  }
  const total = parseInt(m[2], 10)
  const sequence: string[] = []
  const durations: number[] = []
  const sizes: number[] = []
  let playbackFirst = 0

  for (let i = 1; i <= total; i++) {
    // wait until the status hint reports this segment's index (advance already happened)
    await p
      .waitForFunction(
        (idx) => {
          const els = Array.from(document.querySelectorAll('[role="status"]'))
          const el = els.find((e) => (e.textContent || '').includes('语音进度'))
          return !!el && el.textContent != null && el.textContent.includes(`第 ${idx} / `)
        },
        i,
        { timeout: 30000 },
      )
      .catch(() => {})
    const hint = (await hintLoc.innerText().catch(() => '')).trim()
    sequence.push(hint)

    // capture this segment's blob -> verify complete WAV (no truncation)
    const cap = await captureAudio(p, audio)
    sizes.push(cap.size)
    const wav = wavInfo(cap.buf)
    durations.push(typeof wav.duration_s === 'number' ? (wav.duration_s as number) : 0)

    // Play this segment NATURALLY to its end (no seek). `onEnded` then advances to the
    // next segment. This proves every segment plays to full completion in order with
    // no overlap/omission/truncation — not merely "started playing".
    // Play this segment NATURALLY to its end. IMPORTANT: the app's SpeechPlayer
    // swaps `src` in its `onEnded` handler, which synchronously resets `ended`
    // back to false — so we must listen for the `ended` event itself (fired once
    // per natural completion), not poll `el.ended`.
    const segPlayMs = await audio.evaluate(
      (el: HTMLAudioElement) =>
        new Promise<number>((resolve) => {
          const t0 = Date.now()
          let timer: ReturnType<typeof setTimeout>
          const finish = (ms: number) => {
            clearTimeout(timer)
            el.removeEventListener('ended', onEnded)
            resolve(ms)
          }
          const onEnded = () => finish(Date.now() - t0)
          timer = setTimeout(() => finish(-1), 180000)
          el.addEventListener('ended', onEnded)
          el.currentTime = 0
          void el.play()
        }),
      { timeout: 200000 },
    )
    if (i === 1) playbackFirst = segPlayMs
    if (segPlayMs < 0) {
      sequence.push(`SEGMENT_${i}_TIMEOUT`)
      break
    }
  }
  const finalHint = (await hintLoc.innerText().catch(() => '')).trim()
  return {
    segments: total,
    hint_sequence: sequence,
    segment_durations_s: durations,
    segment_sizes: sizes,
    final_hint: finalHint,
    playback_first_segment_s: playbackFirst,
  }
}

async function captureAudio(p: Page, audio: Locator): Promise<{ size: number; buf: Buffer; src: string }> {
  // wait for the SpeechPlayer effect to assign a real blob src
  await p.waitForFunction(() => {
    const el = document.querySelector('audio[aria-label="播放语音"]') as HTMLAudioElement | null
    return !!(el && el.src && el.src.startsWith('blob:'))
  }, undefined, { timeout: 10000 }).catch(() => {})
  const data = await audio.evaluate(async (el: HTMLAudioElement) => {
    if (!el.src) return { base64: '', size: 0, src: '' }
    const resp = await fetch(el.src)
    const ab = await resp.arrayBuffer()
    const bytes = new Uint8Array(ab)
    let bin = ''
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i])
    return { base64: btoa(bin), size: bytes.length, src: el.src }
  })
  return { size: data.size, buf: Buffer.from(data.base64, 'base64'), src: data.src }
}

// Records an honest FAIL result when a case cannot even reach the audio phase
// (e.g. LLM decode stall -> no reply -> no audio). Ensures the result JSON always
// contains all 8 cases so "统计数与明细一致" is satisfied and a failed case is
// never silently dropped.
function makeFailResult(
  id: string,
  kind: string,
  userText: string,
  assistantText: string,
  llmWallMs: number,
  errorMessage: string,
  phases: PhaseResult,
  sampleFile: string,
): CaseResult {
  return {
    case: id,
    kind,
    text: userText,
    input_text_len: userText.length,
    assistant_text_len: assistantText.length,
    assistant_preview: assistantText.slice(0, 80),
    llm_wall_ms: llmWallMs,
    phases,
    sample_file: sampleFile,
    sample_size_bytes: 0,
    wav: { error: errorMessage },
    synth_wall_ms: -1,
    first_segment_return_ms: -1,
    first_playable_ms: -1,
    segments: 0,
    audio_duration_total_s: 0,
    segment_durations_s: [],
    browser_played_s: 0,
    playback_first_segment_s: 0,
    playback_completed: false,
    abnormal_interrupt: true,
    no_duplicate_overlap: false,
    stop_response_ms: -1,
    rtf: null,
    verify_duration_ms: 0,
    error_message: errorMessage,
    browser_chain: 'FAIL',
    human_listening: '未生成音频（用例失败）',
  }
}

// Run phases A-E (+F/G/H/I where applicable) for one case.
async function runCase(
  p: Page,
  id: string,
  kind: string,
  userText: string,
  expectMultiSegment: boolean,
  doStopAndReplay: boolean,
): Promise<void> {
  const phases: PhaseResult = {}
  const sampleFile = `${id}-${kind}.wav`
  let errorMessage = ''

  // Use a fresh session per case so prompt context does not accumulate across cases
  // and each case has exactly one audio element / one multi-segment hint.
  let assistantText = ''
  let llmWallMs = -1
  let gen: { status: string; wallMs: number; segmentsReturned: number } = { status: 'N/A', wallMs: -1, segmentsReturned: 0 }
  let audio: Locator
  try {
    await startFreshSession(p)
    const sent = await send(p, userText)
    llmWallMs = sent.llmWallMs
    assistantText = sent.assistantText

    // A: TTS returns audio (HTTP) + wall-clock synthesis time
    gen = await generateSpeechForLast(p)
    phases.A = gen.status
    audio = p.locator('audio[aria-label="播放语音"]').last()
  } catch (e) {
    errorMessage = String(e)
    phases.A = 'FAIL'
    results.push(makeFailResult(id, kind, userText, assistantText, llmWallMs, errorMessage, phases, sampleFile))
    console.log(`[${id}] ${kind} chain=FAIL (early error, recorded) error=${errorMessage}`)
    return
  }
  const synthWallMs = gen.wallMs
  const firstSegmentReturnMs = gen.wallMs
  const tPlayStart = Date.now()

  // B/C: browser fetched + decoded audio
  let size = 0
  let buf = Buffer.alloc(0)
  try {
    const cap = await captureAudio(p, audio)
    size = cap.size
    buf = cap.buf
    phases.B = `fetched ${size} bytes`
  } catch (e) {
    phases.B = `FAIL: ${e}`
    errorMessage = String(e)
  }
  const wav = wavInfo(buf)
  phases.C = wav.error
    ? `decode FAIL: ${wav.error}`
    : `decoded ${wav.duration_s}s @${wav.sample_rate}Hz ${wav.channels}ch`

  // D: enters playing state + single active audio element check (no overlap)
  let playing = false
  let firstPlayableMs = synthWallMs
  let noDuplicateOverlap = true
  try {
    const st = await audio.evaluate((el: HTMLAudioElement) => {
      void el.play()
      return new Promise<{ playing: boolean; paused: boolean; activeAudios: number }>(resolve => {
        const t0 = Date.now()
        const iv = setInterval(() => {
          const all = Array.from(document.querySelectorAll('audio')) as HTMLAudioElement[]
          const active = all.filter((a) => !a.paused && !a.ended).length
          if (!el.paused && el.currentTime > 0) {
            clearInterval(iv)
            resolve({ playing: true, paused: false, activeAudios: active })
          } else if (Date.now() - t0 > 10000) {
            clearInterval(iv)
            resolve({ playing: false, paused: el.paused, activeAudios: active })
          }
        }, 100)
      })
    })
    playing = st.playing
    firstPlayableMs = synthWallMs + (Date.now() - tPlayStart)
    noDuplicateOverlap = st.activeAudios <= 1
    phases.D = st.playing ? `PLAYING (active_audio=${st.activeAudios})` : `paused=${st.paused}`
  } catch (e) {
    phases.D = `FAIL: ${e}`
    errorMessage = errorMessage || String(e)
  }

  // E: progress really advances
  let progressOk = false
  let browserPlayedS = 0
  if (playing) {
    const c1 = await audio.evaluate((el: HTMLAudioElement) => el.currentTime)
    await p.waitForTimeout(1200)
    const c2 = await audio.evaluate((el: HTMLAudioElement) => el.currentTime)
    progressOk = c2 > c1
    browserPlayedS = Math.max(browserPlayedS, c2)
    phases.E = progressOk ? `currentTime ${c1.toFixed(2)}s -> ${c2.toFixed(2)}s` : 'NO_PROGRESS'
  } else {
    phases.E = 'SKIPPED (not playing)'
  }

  // F: multi-segment ordered playback (full chain, no overlap/omission/truncation)
  let chainOkForSegments = true
  let orderedSegments = 0
  let segmentDurations: number[] = []
  let playbackFirstSeg = 0
  let verifyMs = 0
  let multiSegAllEnded = false
  if (expectMultiSegment) {
    const tF = Date.now()
    const v = await verifyOrderedPlayback(p, audio)
    verifyMs = Date.now() - tF
    orderedSegments = v.segments
    segmentDurations = v.segment_durations_s
    playbackFirstSeg = v.playback_first_segment_s
    if (v.segments > 1) {
      const expected = Array.from({ length: v.segments }, (_, i) => i + 1)
      const observed = v.hint_sequence
        .map((h) => parseInt(h.match(/第\s*(\d+)\s*\/\s*(\d+)\s*段/)?.[1] ?? '0', 10))
        .filter((n) => n > 0)
      const ordered = JSON.stringify(observed) === JSON.stringify(expected)
      const perSegOk = v.segment_durations_s.every((d) => d > 0) && v.segment_sizes.every((s) => s > 0)
      const noTimeout = !v.hint_sequence.some((h) => h.includes('TIMEOUT'))
      multiSegAllEnded = ordered && perSegOk && noTimeout && v.playback_first_segment_s > 0
      browserPlayedS = v.segment_durations_s.reduce((a, b) => a + b, 0)
      phases.F =
        `segments=${v.segments} ordered=${ordered} perSegWavOk=${perSegOk} ` +
        `firstSegNaturalEnd=${v.playback_first_segment_s > 0} ` +
        `hints=${JSON.stringify(v.hint_sequence)}`
      chainOkForSegments = multiSegAllEnded
    } else {
      phases.F = `single segment (no multi-segment hint), ordered_verification=N/A`
      chainOkForSegments = true
    }
  } else {
    phases.F = 'N/A (single segment)'
  }

  // G: play to completion (wait for real 'ended' event with loadedmetadata duration)
  let endedOk = false
  try {
    if (multiSegAllEnded) {
      // Phase F already played every segment (1..N) naturally to its 'ended' event.
      endedOk = true
      phases.G = 'ENDED (all segments completed naturally in Phase F)'
    } else {
      const res = await audio.evaluate((el: HTMLAudioElement) => new Promise<{ ended: boolean; dur: number; ct: number }>(resolve => {
        const startNearEnd = () => {
          const dur = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : 0
          let done = false
          const finish = (ended: boolean) => {
            if (done) return
            done = true
            clearTimeout(timer)
            el.removeEventListener('ended', onEnded)
            resolve({ ended, dur, ct: el.currentTime })
          }
          const onEnded = () => finish(true)
          el.addEventListener('ended', onEnded)
          if (dur > 1.5) {
            el.currentTime = Math.max(0, dur - 1.2)
          }
          if (el.ended) {
            finish(true)
            return
          }
          void el.play()
          const waitMs = dur > 0 ? Math.max(15000, Math.ceil(dur * 1000) + 5000) : 30000
          const timer = setTimeout(() => finish(el.ended), waitMs)
        }
        if (el.readyState >= 1 && Number.isFinite(el.duration) && el.duration > 0) {
          startNearEnd()
        } else {
          const onMeta = () => {
            el.removeEventListener('loadedmetadata', onMeta)
            startNearEnd()
          }
          el.addEventListener('loadedmetadata', onMeta)
          setTimeout(() => {
            el.removeEventListener('loadedmetadata', onMeta)
            startNearEnd()
          }, 5000)
        }
      }))
      endedOk = res.ended
      if (res.dur > 0) browserPlayedS = Math.max(browserPlayedS, res.dur)
      phases.G = endedOk ? `ENDED (dur=${res.dur.toFixed(2)}s)` : `DID_NOT_END (dur=${res.dur}, ct=${res.ct})`
    }
  } catch (e) {
    phases.G = `FAIL: ${e}`
    errorMessage = errorMessage || String(e)
  }

  // H: user stop + confirm playback stops advancing + record stop response time
  let pausedOk = false
  let stopResponseMs = 0
  try {
    await audio.evaluate((el: HTMLAudioElement) => {
      el.currentTime = 0
      void el.play()
    })
    await p.waitForTimeout(450)
    const tStop = Date.now()
    await audio.evaluate((el: HTMLAudioElement) => { el.pause() })
    const pausedAfter = await audio.evaluate((el: HTMLAudioElement) => ({ paused: el.paused, ct: el.currentTime }))
    stopResponseMs = Date.now() - tStop
    await p.waitForTimeout(500)
    const ctLater = await audio.evaluate((el: HTMLAudioElement) => ({ paused: el.paused, ct: el.currentTime }))
    pausedOk = pausedAfter.paused && ctLater.paused && Math.abs(ctLater.ct - pausedAfter.ct) < 0.05
    phases.H = pausedOk ? `PAUSED (${stopResponseMs}ms, ct=${ctLater.ct.toFixed(2)}s)` : `NOT_PAUSED`
  } catch (e) {
    phases.H = `FAIL: ${e}`
    errorMessage = errorMessage || String(e)
  }

  // I: replay after stop
  let replayOk = true
  if (doStopAndReplay) {
    replayOk = false
    try {
      const st = await audio.evaluate((el: HTMLAudioElement) => {
        el.currentTime = 0
        void el.play()
        return new Promise<{ playing: boolean; ct: number; activeAudios: number }>(resolve => {
          const t0 = Date.now()
          const iv = setInterval(() => {
            const all = Array.from(document.querySelectorAll('audio')) as HTMLAudioElement[]
            const active = all.filter((a) => !a.paused && !a.ended).length
            if (!el.paused && el.currentTime > 0.2) {
              clearInterval(iv)
              resolve({ playing: true, ct: el.currentTime, activeAudios: active })
            } else if (Date.now() - t0 > 10000) {
              clearInterval(iv)
              resolve({ playing: false, ct: el.currentTime, activeAudios: active })
            }
          }, 150)
        })
      })
      replayOk = st.playing && st.activeAudios <= 1
      noDuplicateOverlap = noDuplicateOverlap && st.activeAudios <= 1
      await audio.evaluate((el: HTMLAudioElement) => { el.pause() })
      phases.I = replayOk ? `REPLAYED (ct=${st.ct.toFixed(2)}s)` : 'NO_REPLAY'
    } catch (e) {
      phases.I = `FAIL: ${e}`
      errorMessage = errorMessage || String(e)
    }
  } else {
    phases.I = 'N/A'
  }

  writeFileSync(path.join(AUDIO_DIR, sampleFile), buf)

  const audioDurationTotal = segmentDurations.length > 0
    ? segmentDurations.reduce((a, b) => a + b, 0)
    : (typeof wav.duration_s === 'number' ? (wav.duration_s as number) : 0)
  const rtf = audioDurationTotal > 0 ? Number(((synthWallMs / 1000) / audioDurationTotal).toFixed(3)) : null
  const finalSegments = orderedSegments || gen.segmentsReturned || 1

  const chainOk =
    phases.A === '200' &&
    size > 0 &&
    !wav.error &&
    playing &&
    progressOk &&
    chainOkForSegments &&
    endedOk &&
    pausedOk &&
    replayOk &&
    noDuplicateOverlap

  results.push({
    case: id,
    kind,
    text: userText,
    input_text_len: userText.length,
    assistant_text_len: assistantText.length,
    assistant_preview: assistantText.slice(0, 80),
    llm_wall_ms: llmWallMs,
    phases,
    sample_file: sampleFile,
    sample_size_bytes: size,
    wav,
    synth_wall_ms: synthWallMs,
    first_segment_return_ms: firstSegmentReturnMs,
    first_playable_ms: firstPlayableMs,
    segments: finalSegments,
    audio_duration_total_s: Math.round(audioDurationTotal * 100) / 100,
    segment_durations_s: segmentDurations,
    browser_played_s: Math.round(browserPlayedS * 100) / 100,
    playback_first_segment_s: Math.round(playbackFirstSeg) / 1000,
    playback_completed: endedOk,
    abnormal_interrupt: !chainOk,
    no_duplicate_overlap: noDuplicateOverlap,
    stop_response_ms: stopResponseMs,
    rtf,
    verify_duration_ms: verifyMs,
    error_message: errorMessage,
    browser_chain: chainOk ? 'PASS' : 'FAIL',
    human_listening: '待人工试听（样本已保留）',
  })

  console.log(
    `[${id}] ${kind} chain=${chainOk ? 'PASS' : 'FAIL'} llm=${(llmWallMs / 1000).toFixed(1)}s ` +
    `assistant_chars=${assistantText.length} synth=${(synthWallMs / 1000).toFixed(1)}s ` +
    `segs=${finalSegments} audio=${audioDurationTotal.toFixed(1)}s rtf=${rtf ?? 'N/A'} ` +
    `G=${phases.G} H=${phases.H} I=${phases.I}`,
  )
}

test.beforeAll(async ({ browser }) => {
  // Set timeout for THIS hook (cold TTS load can take minutes); does not affect tests.
  test.setTimeout(480_000)
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  page = await context.newPage()
  await adminLogin(page)
  // Warm up TTS so test cases measure warm synthesis. The FIRST request may incur a
  // cold model load (minutes); record that wall time for the performance report (#2).
  try {
    await startFreshSession(page)
    const sent = await send(page, '你好。')
    const t0 = Date.now()
    const g = await generateSpeechForLast(page)
    const audio = page.locator('audio[aria-label="播放语音"]').last()
    const cap = await captureAudio(page, audio).catch(() => ({ size: 0, buf: Buffer.alloc(0), src: '' }))
    const w = wavInfo(cap.buf)
    const dur = typeof w.duration_s === 'number' ? (w.duration_s as number) : 0
    warmup = {
      status: g.status,
      cold_wall_ms: Date.now() - t0,
      llm_wall_ms: sent.llmWallMs,
      assistant_text_len: sent.assistantText.length,
      audio_duration_s: dur,
      segments: g.segmentsReturned || 1,
    }
    console.log(
      `[warmup] TTS cold-load status=${g.status} wall=${(warmup.cold_wall_ms / 1000).toFixed(1)}s ` +
      `llm=${(sent.llmWallMs / 1000).toFixed(1)}s chars=${sent.assistantText.length} audio=${dur}s`,
    )
  } catch (e) {
    warmup = {
      status: 'FAIL',
      cold_wall_ms: -1,
      llm_wall_ms: -1,
      assistant_text_len: 0,
      audio_duration_s: 0,
      segments: 0,
    }
    console.log(`[warmup] TTS cold-load FAILED: ${e}`)
  }
})

test.afterAll(() => {
  const passed = results.filter(r => r.browser_chain === 'PASS').length
  const out = { warmup, results }
  writeFileSync(RESULT_PATH, JSON.stringify(out, null, 2), 'utf8')
  console.log(`\n=== BROWSER AUDIO RESULT === PASS=${passed} FAIL=${results.length - passed} total=${results.length}`)
  console.log(`warmup=${JSON.stringify(warmup)}`)
  console.log(`samples dir: ${AUDIO_DIR}`)
  console.log(`written: ${RESULT_PATH}`)
})

test.describe('R13-06-WINDOWS-02 浏览器真实语音播放验收', () => {
  test.describe.configure({ mode: 'serial' })
  test.setTimeout(1200_000)

  test('01 简短问候', async () => {
    await runCase(page, '01', 'greeting', '你好。', false, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('02 普通聊天', async () => {
    await runCase(page, '02', 'chat', '今天天气真不错，我们随便聊聊天吧。', false, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('03 数字及单位', async () => {
    await runCase(page, '03', 'numbers', '这台电脑的显存是24GB，价格是12999元。', false, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('04 疑问句', async () => {
    await runCase(page, '04', 'question', '请问你今天过得怎么样？', false, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('05 100字以上文本', async () => {
    await runCase(page, '05', 'over100', '请用一百字以上详细介绍你自己的名字由来和性格特点。', true, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('06 300字以上文本', async () => {
    await runCase(page, '06', 'over300', '请用三百字以上详细地介绍你的角色设定、你擅长的领域、你喜欢的活动，以及你对用户的态度。', true, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('07 多段连续播放', async () => {
    await runCase(page, '07', 'multisegment', '请用三段话分别介绍你的名字、你的性格、你的爱好，每段至少五句话。', true, false)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })

  test('08 中途停止后再次播放', async () => {
    await runCase(page, '08', 'stop_replay', '请用两段话介绍你自己，每段至少四句话。', true, true)
    expect(results.at(-1)?.browser_chain).toBe('PASS')
  })
})
