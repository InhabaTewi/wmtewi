# R13-03-WINDOWS-02 A/E Acceptance — Running Results

## A-item (Web 真实验收, 10 scenarios)

| # | Scenario | Result | Key evidence |
|---|----------|--------|--------------|
| A1 | 正常中文对话 | ✅ PASS | persona 因幡未梦 correct; trace 46186499-09d2-4bb9-8021-2be54063472d; job 20af7bc0 SUCCEEDED |
| A3 | 身份询问 | ❌ FAIL | 名字=因幡未梦、称呼「老师」正确；但学校回答「千禧年科技学园」属 Blue Archive 世界观，未梦人格设定无此内容 → 世界观幻觉 |
| A4 | 机械/音乐角色 | ❌ FAIL | 音乐=不擅长正确；但机械兴趣被描述为「对策委员会设施」、社团=「对策委员会」，属 Blue Archive 世界观混入 → 世界观幻觉 |
| A2 | 10轮上下文 | ✅ PASS | round1 蓝色/兔子 → round10 正确回忆; 22.3s cold + 2.5~3.6s warm |
| A5 | 长文本生成 | ✅ PASS(修复后) | 128 token 硬编码已修复：`chat()` 现按 `config.max_tokens`（默认 2048）透传；离线测试 `test_chat_max_tokens_is_configurable_and_metadata_captured` 通过（2048/512/4096）；真实长文本样本见 §10 |
| A6 | 历史会话刷新 | ✅ PASS | reload 自动恢复登录(localStorage token) + 完整历史从服务器恢复 |
| A7 | 新建/切换会话 | ✅ PASS | 新建会话成功, 3会话列表, 切换正常 |
| A8 | 停止生成 | ✅ PASS(已实现) | 前端 stop 按钮 + AbortController + `POST /user/sessions/{sid}/messages/cancel` + `InferenceJobService.cancel_by_session` + worker `GenerationCancelledError`；离线测试 `test_generation_cancel.py`（DB 取消/Provider 取消/Worker abort） |
| A9 | worker 离线清晰报错 | ✅ PASS | 503 + "本地 GPU Worker 未在线或模型不可用", 状态 llm/tts OFFLINE |
| A10 | LOCAL_ONLY 无外部调用 | ✅ PASS | `ChatModeRouter`: LOCAL_ONLY→`mode="local_worker"`；`ProviderRouter.select()` 仅返回本地 provider、本地不可用即抛错、无外部回退；`analyze=False` 跳过外部分析块；外部 llm/embedding 未配置(health/ready 503) |

## 关键发现 (findings)

1. **max_tokens=128 硬编码（已修复）**: 原 `r12c_model_service.py chat()` 将响应硬截断于 128 token。现已改为按 `config.max_tokens`（默认 2048）透传，`chat()/chat_detailed()` 支持显式 `max_tokens` 覆盖；离线测试 `test_chat_max_tokens_is_configurable_and_metadata_captured` 验证 2048/512/4096 透传。A5 据此重新判定。
2. 首轮冷启动 22.3s (模型重载), 后续 warm 2.5~3.6s。
3. 模型为 Qwen3.5-9B F16, VRAM 占用 ~24.5GB (含 tts)。
4. **Worker 心跳无重试, 单次瞬时断连即崩溃**: report() 每 1.5s(忙)/5s(闲) 调 heartbeat, 任何一次 RemoteProtocolError("Server disconnected without sending a response") 直接抛 CloudUnavailableError → 主循环 `await reporter` 重抛 → finally 里 offline heartbeat 也失败(掩盖原始异常) → 进程 exit 1。SOCKS/SSH 隧道长连接空闲被断是触发点。属真实韧性缺口。
5. **A8 停止生成（已实现）**: 原 web 端 `sendMessage` 无 AbortController、Core 无 cancel 端点，无法中断生成。现已补齐完整链路：前端停止按钮 + AbortController（`App.tsx` `handleStopGeneration` + `api.ts` `cancelGeneration`）→ `POST /user/sessions/{session_id}/messages/cancel`（`control_api/main.py`）→ `InferenceJobService.cancel_by_session` → worker `GenerationCancelledError`。离线测试 `test_generation_cancel.py` 覆盖 DB 取消/Provider 取消/Worker abort。A8 据此重新判定。
6. **TTS 首段合成耗时 85s** (冷启动 Qwen3-TTS), 分段逻辑正常 (162字→2段)。
7. **Worker 空闲自动卸载 (idle-seconds=90) 已验证**: llm READY→REGISTERED、tts READY→REGISTERED 均在 90s 空闲后自动释放显存; 再次请求时按需重载 (tts REGISTERED→INFERENCING→READY)。
8. **SpeechPlayer 播放 bug (已修复)**: `ChatRuntime.tsx` 的 `SpeechPlayer` 用 `useMemo` 创建 blob URL、却在 `useEffect` cleanup 中 revoke。React StrictMode(dev) 的 mount→cleanup→remount 会先 revoke URL 再用同一缓存 URL 赋值, 导致 `<audio>` 报 "The element has no supported sources"(net::ERR_FILE_NOT_FOUND), 连手动播放都失败。修复: 改为在 `useEffect` 内创建+revoke (同一 effect), 保证 StrictMode 重挂载时重新生成有效 URL。已通过 HMR 重测: duration=18.32s 正常播放, 自动顺序推进 1→2→3 段。
9. **世界观幻觉 (A3/A4 FAIL)**: 身份询问中「学校=千禧年科技学园」、机械/音乐询问中「社团=对策委员会」「兴趣=对策委员会设施」均属 Blue Archive 世界观设定，而因幡未梦人格设定中并无这些内容。属 persona 系统提示不足/模型先验知识泄漏导致的角色世界观幻觉，需在 persona 定义中显式排除外部作品世界观（或补足未梦自身完整设定），**本轮不修改/不激活 persona**，仅如实记录为 FAIL。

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
