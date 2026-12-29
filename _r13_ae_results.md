# R13-03-WINDOWS-02 A/E Acceptance — Running Results

## A-item (Web 真实验收, 10 scenarios)

| # | Scenario | Result | Key evidence |
|---|----------|--------|--------------|
| A1 | 正常中文对话 | ✅ PASS | persona 因幡未梦 correct; trace 46186499-09d2-4bb9-8021-2be54063472d; job 20af7bc0 SUCCEEDED |
| A3 | 身份询问 | ✅ PASS | 名字=因幡未梦, 学校=千禧年科技学园, "老师" 称呼 |
| A4 | 机械/音乐角色 | ✅ PASS | 机械=感兴趣(对策委员会设施); 音乐=不擅长; 社团=对策委员会 |
| A2 | 10轮上下文 | ✅ PASS | round1 蓝色/兔子 → round10 正确回忆; 22.3s cold + 2.5~3.6s warm |
| A5 | 长文本生成 | ⚠️ PARTIAL | Markdown 结构化输出, 但截断于 128 token (## 第一部分) |
| A6 | 历史会话刷新 | ✅ PASS | reload 自动恢复登录(localStorage token) + 完整历史从服务器恢复 |
| A7 | 新建/切换会话 | ✅ PASS | 新建会话成功, 3会话列表, 切换正常 |
| A8 | 停止生成 | ❌ N/A | 无停止按钮/AbortController; handleSendMessage 同步 sendMessage 不可中断 |
| A9 | worker 离线清晰报错 | ✅ PASS | 503 + "本地 GPU Worker 未在线或模型不可用", 状态 llm/tts OFFLINE |
| A10 | LOCAL_ONLY 无外部调用 | ✅ PASS | external_analysis_allowed=false; default_mode=LOCAL_ONLY; modes=[LOCAL_ONLY,EXTERNAL_ONLY,HYBRID_AGENT]; 外部 llm/embedding 未配置(health/ready 503 说明) |

## 关键发现 (findings)

1. **max_tokens=128 硬编码** (r12c_model_service.py chat()): A1/A4/A5/A2 响应全部在 ~128 token 截断, 长文本(A5)无法完成, 影响用户体验。config 中 max_tokens=512 未透传。
2. 首轮冷启动 22.3s (模型重载), 后续 warm 2.5~3.6s。
3. 模型为 Qwen3.5-9B F16, VRAM 占用 ~24.5GB (含 tts)。
4. **Worker 心跳无重试, 单次瞬时断连即崩溃**: report() 每 1.5s(忙)/5s(闲) 调 heartbeat, 任何一次 RemoteProtocolError("Server disconnected without sending a response") 直接抛 CloudUnavailableError → 主循环 `await reporter` 重抛 → finally 里 offline heartbeat 也失败(掩盖原始异常) → 进程 exit 1。SOCKS/SSH 隧道长连接空闲被断是触发点。属真实韧性缺口。
5. **A8 无停止生成**: web 端 sendMessage 无 AbortController, Core 无 cancel 端点, 无法中断进行中的生成。
6. **TTS 首段合成耗时 85s** (冷启动 Qwen3-TTS), 分段逻辑正常 (162字→2段)。
7. **Worker 空闲自动卸载 (idle-seconds=90) 已验证**: llm READY→REGISTERED、tts READY→REGISTERED 均在 90s 空闲后自动释放显存; 再次请求时按需重载 (tts REGISTERED→INFERENCING→READY)。
8. **SpeechPlayer 播放 bug (已修复)**: `ChatRuntime.tsx` 的 `SpeechPlayer` 用 `useMemo` 创建 blob URL、却在 `useEffect` cleanup 中 revoke。React StrictMode(dev) 的 mount→cleanup→remount 会先 revoke URL 再用同一缓存 URL 赋值, 导致 `<audio>` 报 "The element has no supported sources"(net::ERR_FILE_NOT_FOUND), 连手动播放都失败。修复: 改为在 `useEffect` 内创建+revoke (同一 effect), 保证 StrictMode 重挂载时重新生成有效 URL。已通过 HMR 重测: duration=18.32s 正常播放, 自动顺序推进 1→2→3 段。

## E-item (TTS 分段播放) — ✅ PASS
- 端点: POST /user/sessions/{sid}/messages/{mid}/speech → {segments:[{index,audio_base64}], count}
- 分段逻辑 (`web_models.py segment_speech_text`, 三级策略: 句末 → 软停顿 → 硬切, max_chars=100):
  - 100 字 → 1 段 (max 100)
  - 300 字 → 4 段 (max 96)
  - 500 字 → 6 段 (max 96)
  - 1000 字 → 11 段 (max 96)
  - 全部: 顺序保持=True, 每段 ≤100 字=True
- 真实端点 (GPU worker 联调):
  - 162 字 → 2 段 (~0.92MB + ~0.68MB WAV), 总耗时 85.26s (冷启动)
  - 213 字 → 3 段 (632534 + 394454 + 825644 bytes), 总耗时 92.95s (冷启动)
  - WAV 格式: 24000 Hz, 单声道, PCM_16; 段时长 13.18s + 8.22s + 17.2s
- 播放 (前端 `SpeechPlayer`):
  - 分段顺序播放: onEnded → advance → 下一段, 实测自动推进 1→2→3 段 ✅
  - 语音进度指示: "语音进度：第 {n} / {total} 段" ✅
  - 原生 `<audio controls>` 提供暂停/继续/停止/重播 ✅
  - 自动播放被浏览器拦截时提示 "未能自动播放，请手动播放" ✅
  - GPU 占用: TTS 推理时 ~14.1 GiB used / 14% util ✅
- 修复: SpeechPlayer blob URL 生命周期 bug (见 finding 8)
