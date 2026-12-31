# WMTEWI-R13-06-WINDOWS-02-R2 综合验收报告（脱敏版）

- **任务编号**：`WMTEWI-R13-06-WINDOWS-02-R2`
- **工作区**：`D:\AIGC\wmtewi-r13-06-integration`
- **集成分支**：`integration/wmtewi-r13-06-windows-gpu`
- **基准基线**：`74df9419e6c946e2cffd3bb4d50b0534b3ccc903`（承接 R1 提交链 `9edae9c` / `c87ce83` / `69d3f4a`）
- **硬件与入口**：Windows 本地 RTX 5090（32,607 MiB VRAM，驱动 581.29）；候选 Web 入口 `http://127.0.0.1:25317/tewi/`；候选 Core 入口 `http://127.0.0.1:25316`（经本地 SSH 端口转发，未触碰正式生产、旧 T09 或人格 V5）。

---

## 1. 总览结论

| 验收维度 | 状态 | 实测核心指标 |
|---|---|---|
| 接手现场排查与音频阻塞根因修复 | **PASS** | 根因定位为 `llama-server b11146` 提示 RAM 缓存触发 Qwen3.5-9B slot 0 CUDA 死锁 + Worker 超时未强杀回收 + Playwright 阶段 G 结束监听缺陷 |
| 浏览器 30 项真实验收 | **PASS** | `30 / 30 PASS`（`apps/R13-06-WINDOWS-02/BROWSER_30_RESULT.json`，含离线/恢复、三模式、390px 移动端） |
| 浏览器真实语音播放专项 | **PASS** | `8 / 8 PASS`（冷启动预热 49.7s + 01~08 全场景，覆盖 2~11 段连续播放、自然播完、中途 10~12ms 停止及重播） |
| 30 分钟真实混合负载 | **PASS** | 实际运行 `1803.1s`（≥1800s），总请求 `365 / 365` 成功（LLM 231 / TTS 119 / Embedding 15），异常 0，OOM 0 |
| GPU 显存矩阵与共存策略 | **PASS** | 峰值显存 `26,098 MiB`，最低剩余 `6,004 MiB`；LLM + TTS 可安全双驻留，Embedding 按需轮换卸载（残留 22.0 MiB） |
| Embedding 1536 维真实运行 | **PASS** | `Alibaba-NLP/gte-Qwen2-1.5B-instruct` 真实 1536 维，12/12 组 `near > far`，5 轮稳定性全通过 |
| 一键启动工具与静默模式 | **PASS** | 完成 2 轮真实 `stop → start(-NoBrowser) → status` + 重复启动幂等检查；自动化不弹浏览器，双击 `启动未梦.cmd` 才打开一次 Web |
| 自动化回归与前端构建 | **PASS** | 后端 `pytest` **387 passed / 0 failed / 0 skipped**；前端 `vitest` **37 passed（11 文件）**；`tsc -b && vite build` 通过 |
| Excel 最终交付物核验 | **PASS** | `R13-06-WINDOWS-02/WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx`（62,284 Bytes，16 工作表），经 `openpyxl` 二次校验通过 |
| 历史保留：算术精确性（`1234 × 5678`） | **FAIL** | 保留实测事实：模型曾回答 `7006852`（正确 `7006652`，误差 `+200`）；GPU 推理链路 PASS，算术精度 FAIL |
| 历史保留：1592 字超长文本 TTS（`>7min`） | **BLOCKED** | 受限于 `/speech` 按 100 字切段后串行整包返回的阻塞架构，留待 `R13-10` 流式 TTS 阶段解决 |

---

## 2. 本轮关键修复明细

### 2.1 产品代码修复
1. `apps/local_model_worker/r12c_model_service.py`
   - 启动 `llama-server` 增加 `--cache-ram 0`，避免混合循环架构在 RAM 提示缓存累积后触发 CUDA decode 死锁。
   - 新增 `force_stop()`；当 `/v1/chat/completions` 抛出 `httpx.TimeoutException` 时立即强杀残留 `llama-server` 进程并返回 `MODEL_GENERATION_TIMEOUT`，避免 slot 0 永久卡死。
2. `apps/local_model_worker/gpu_pool.py`
   - `ensure_ready()` 检测到 `READY` 槽位底层进程已退出（`pid is None`）时，自动回收到 `SUSPENDED` 并在下一次租约请求自动重新加载，实现产品级自恢复。
   - 保持真实模型身份与音色身份（`Qwen3.5-9B`、`Qwen3-TTS-12Hz-1.7B-VoiceDesign` / `因幡未梦v1`、`Alibaba-NLP/gte-Qwen2-1.5B-instruct`）上报。
3. `apps/web/src/ChatRuntime.tsx`
   - 在 `SpeechPlayer` 中新增「停止语音」按钮并绑定 `stopPlayback()`（暂停并归零 `currentTime`）。
4. `apps/control_api/main.py`（承接云端排序修复）
   - `list_user_session_messages()` 按 `(Message.created_at, case(user=0, else=1), Message.id)` 确定性排序，避免同毫秒消息乱序。
5. `scripts/r13_06_worker_ctl.ps1` 及 `启动未梦.cmd` / `查看未梦状态.cmd` / `停止未梦.cmd`
   - 增加 `-NoBrowser`（优先于 `-OpenBrowser`）与 `--no-browser`/`--no-pause` 静默参数。
   - 重复 `start` 改为幂等返回 `WORKER_ALREADY_RUNNING`，不再抛 `GPU_POOL_BUSY` 或产生重复进程。
   - 人工双击 `启动未梦.cmd` 仅打开一次 `http://127.0.0.1:25317/tewi/` 并暂停展示中文状态；自动化传 `--no-browser` 完全静默。

### 2.2 测试脚本与自动化测试修复
- `apps/web/e2e/r13-06-windows-audio.spec.ts`：隔离每条用例的独立会话、等待 `loadedmetadata` 后再 seek 并监听原生 `ended` 事件、严格强制校验 A~I 全阶段并完整记录首段返回/首次可播放/RTF/停止响应等时序指标。
- 新增单元测试：`tests/test_r12c_model_service.py`（`--cache-ram 0` 与超时 `force_stop()`）、`tests/test_gpu_pool.py`（退出 `READY` 槽位回收重载）、`tests/test_pool_worker_recovery.py`。

---

## 3. 浏览器真实语音播放专项结果（8/8 PASS）

来源：`apps/R13-06-WINDOWS-02/BROWSER_AUDIO_RESULT.json`（总耗时 25.3m，0 死锁，0 报错）。

- **TTS 冷启动预热**：`HTTP 200`，整包冷启动 `49.7s`（含 LLM `21.8s`），112 字 / 2 段，音频 `12.30s`。
- **8 项正式用例**：

| 用例 | 场景 | 回复字数 | LLM(s) | 段数 | 完整合成(s) | 首段返回(s) | 首次可播放(s) | 音频时长(s) | RTF | 停止响应(ms) | 阶段 G / H / I | 判定 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 01 | greeting | 112 | 7.05 | 2 | 36.30 | 36.30 | 36.44 | 11.10 | 3.271 | 10 | ENDED / PAUSED / — | **PASS** |
| 02 | chat | 201 | 3.43 | 3 | 71.77 | 71.77 | 71.88 | 9.18 | 7.821 | 10 | ENDED / PAUSED / — | **PASS** |
| 03 | numbers | 346 | 4.96 | 5 | 121.10 | 121.10 | 121.22 | 11.34 | 10.682 | 10 | ENDED / PAUSED / — | **PASS** |
| 04 | question | 293 | 4.44 | 5 | 109.85 | 109.85 | 109.96 | 7.60 | 14.454 | 12 | ENDED / PAUSED / — | **PASS** |
| 05 | over100 | 263 | 3.96 | 4 | 106.27 | 106.27 | 106.38 | 55.39 | 1.919 | 10 | ENDED(1/4→4/4) / PAUSED / — | **PASS** |
| 06 | over300 | 473 | 6.01 | 6 | 177.56 | 177.56 | 177.68 | 96.31 | 1.844 | 12 | ENDED(1/6→6/6) / PAUSED / — | **PASS** |
| 07 | multisegment | 724 | 8.07 | 11 | 264.85 | 264.85 | 264.97 | 139.26 | 1.902 | 10 | ENDED(1/11→11/11) / PAUSED / — | **PASS** |
| 08 | stop_replay | 320 | 4.46 | 4 | 131.79 | 131.79 | 131.90 | 65.13 | 2.023 | 10 | ENDED(1/4→4/4) / PAUSED / REPLAYED | **PASS** |

> 注：由于当前 Control API `/speech` 按 `SPEECH_MAX_SEGMENT_CHARS=100` 切段并串行合成完全部段后才返回单个 HTTP 200 JSON，因此 `首段返回耗时 == 完整合成耗时`。

---

## 4. 30 分钟混合负载、GPU 显存与 Embedding 核验

- **混合负载**（`R13-06-WINDOWS-02/MIXED_LOAD_RESULT.json`）：
  - 实际运行时长 `1803.1s`（时间跨度 `1800.4s`），总请求 `365`（362 次迭代 + 3 次预热），成功率 `100%`，异常 `0`。
  - **LLM**：`231 / 231`，TTFT p50 `0.098s` / p95 `0.1156s`，平均 `45.17 tok/s`，平均延迟 `2.226s`，累计 `36,485` completion tokens。
  - **TTS**：`119 / 119`，单段热启动平均 `5.015s`（min `3.326s` / median `4.586s` / max `8.742s`），累计音频 `365.316s`，平均 RTF `1.6353`。
  - **Embedding**：`15 / 15`，平均 `11.818s`（含冷加载均值 `10.8s`），100% `near > far`，模型重载 `15` 次，池平均等待 `0.384s`。
- **GPU 显存（RTX 5090 32,607 MiB）**：
  - 空载基线：`used 4,772 MiB / free 27,330 MiB`。
  - LLM + TTS 双驻留实测：`used 25,398 MiB / free 6,704 MiB`（32°C）；矩阵基线 `C_co_resident`：`used 29,254 MiB / free 2,848 MiB`。
  - 30 分钟混合负载峰值（`iteration_342`）：`used 26,098 MiB / free 6,004 MiB`，全程 0 OOM。
- **Embedding 实测**（`R13-06-WINDOWS-02/EMBEDDING_REALRUN_RESULT.json`）：
  - `Alibaba-NLP/gte-Qwen2-1.5B-instruct`，真实 `1536` 维，冷加载 `20.11s` / 二次加载 `8.19s`，36 条文本编码 `0.033s`，12/12 组 `near > far`，5 轮稳定性全通过，卸载后 CUDA 残留 `22.0 MiB`。

---

## 5. 一键启动与自动化回归

- **两轮真实启停 + 幂等验证**：
  - 第 1 轮：`启动未梦.cmd --no-browser` → `查看未梦状态.cmd --no-pause` → `停止未梦.cmd --no-pause`（隧道与 Worker 完整拉起与干净退出）。
  - 第 2 轮：`r13_06_worker_ctl.ps1 start -NoBrowser` → 重复调用 `start -NoBrowser` 返回 `WORKER_ALREADY_RUNNING` 且不创建重复实例、不弹浏览器 → `status` 确认 `CORE_HEALTH=ok`、`ONLINE`、`llm.inference,tts`。
- **自动化回归**：
  - 后端 `pytest tests`：**387 passed, 0 failed, 0 skipped**。
  - 前端 `npx vitest run`：**37 passed, 0 failed, 0 skipped**（11 文件）。
  - 前端 `npm run build`（`tsc -b && vite build`）：**PASS**（42 模块，156ms）。

---

## 6. 剩余问题与待办边界

1. **1592 字超长文本 TTS（`BLOCKED`）**：受限于 `/speech` 串行整包返回架构，待 `R13-10` 实时语音阶段改造为流式首段返回。
2. **本地模型算术精确性（`FAIL`）**：保留 `1234 × 5678 = 7006852`（误差 `+200`）历史记录，后续交由 MCP/计算器工具解决。
3. **云端前端与 Core 待同步部署（`WARN`）**：`ChatRuntime.tsx`（停止语音按钮）与 `control_api/main.py`（消息排序修复）待按 `ALIYUN-HANDOFF-R13-06-R2.md` 同步到阿里云候选环境。
4. **长句 TTS 整包等待时间偏长（`WARN`）**：724 字（11 段）合成耗时 264.8s，需后续流式化与推理加速。
5. **按需待命时 `loaded_model` 为空展示（`WARN`）**：待管理台优化为“待命（按需加载）”。
6. **Lumine2 视觉模型（`NOT_RUN`）**：当前标记 `VISION_STARTUP_PEAK_NOT_VERIFIED` 禁用，待后续独立验证显存峰值。
