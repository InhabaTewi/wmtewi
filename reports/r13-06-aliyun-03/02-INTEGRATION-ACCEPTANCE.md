# R13-06 候选环境联调验收报告（WMTEWI-R13-06-ALIYUN-03）

- **验收分支**：`integration/wmtewi-r13-06-aliyun-final`
- **被测代码基线**：`42046fb`（已合入 Windows 集成基线 `3a771768628dcc05ca0378511732c8825f66642d` 及云端 3 个加固提交：`0ac1583`、`1a7ccf6`、`42046fb`）
- **被测环境**：独立隔离的阿里云 R13-06 候选环境（Core `127.0.0.1:25216`、Web `http://127.0.0.1:25217/tewi/`、PostgreSQL `inaba-r13-06-pg`）
- **真实算力节点**：Windows RTX 5090 Worker `r13-06-web-01`（`NVIDIA GeForce RTX 5090`，32,607 MiB 总显存，经内网隧道与云端 Core 保持心跳与任务调度）
- **总体结论**：**通过（PASS）** — 自动化回归、真实浏览器 RBAC/UI 验证、Chapter 12 全部 15 项真实 RTX 5090 `LOCAL_ONLY` 端到端用例、以及 Chapter 13 持续 930 秒（15 分 30 秒）云端-Windows 长稳联调均完成并验证通过；零 HTTP 500，零异常外模调用，所有临时测试数据已清理。

---

## 1. 自动化构建与单测/E2E 回归（部署前门禁）

| 套件 | 执行命令 | 结果 | 关键覆盖点 |
|---|---|---|---|
| Web TypeScript 检查 | `npx tsc -b` | PASS（0 error） | `ChatRuntime.tsx`、`LocalModelConsole.tsx` 等类型完整 |
| Web 代码检查 | `npm run lint`（`oxlint`） | PASS（0 error） | 零告警、零未用变量 |
| Web 单元测试 | `npx vitest run` | PASS（12 files / 38 tests） | 包含新增 `SpeechPlayer` 第 2 段点击 `停止语音` 重置回第 1 段、重复点击与重播断言；`待命（按需加载）` 文案断言 |
| Web 离线 Playwright | `npx playwright test e2e/chat-runtime.spec.ts` | PASS（7 / 7） | 聊天交互、语音停止、运行时面板、会话切换 |
| Core 全量后端测试 | `pytest` | PASS（0 failed） | 包含新增同毫秒 `created_at` 下 `created_at ASC, id ASC` 确定性排序测试与 Worker 心跳超时判定为 `OFFLINE` 回归测试 |

---

## 2. 线上真实浏览器 RBAC 与 UI 验证（Playwright Live）

在部署 `localhost/inaba-core-r13-06:42046fb` 与 Web bundle（`index-D66g9pTu.js` / `index-BwTz0iEC.css`）后，使用真实 Chromium 对 `http://127.0.0.1:25217/tewi/` 执行 19 项断言：

- **结果**：**19 / 19 PASS**，浏览器 Console Errors = **0**。
- **关键覆盖**：
  1. 未登录拦截：自动展示登录门禁，受保护 API 返回 401。
  2. 错误密码拒绝，正确凭据登录成功并进入聊天主工作台。
  3. 普通用户（`viewer`）RBAC 隔离：访问 `#/users` 显示 `无权限`，调用 `/admin/overview` 返回 HTTP `403`，但 `/user/model-runtime` 正常返回 HTTP `200` 并展示真实 `NVIDIA GeForce RTX 5090` 运行态。
  4. 管理员视图：`LocalModelConsole` 正确展示 `1/2 在线`、`r13-06-web-01`（在线）与 `rtx5090-01`（离线），未加载模型显示 `待命（按需加载）`。
  5. 移动端适配（390px 视口）：零横向溢出（`scrollWidth <= clientWidth`）。

---

## 3. Chapter 12 真实 RTX 5090 `LOCAL_ONLY` 端到端验收（15 项用例）

所有 LLM 与 TTS 用例均强制 `routing_mode: "LOCAL_ONLY"`，经数据库 `inference_jobs` 审计核实 **100% 由真实 Windows Worker `r13-06-web-01`（`provider: "gpu-pool"`）完成**，未触发任何外部付费模型调用。

| 用例 | 场景 | 实测结果 | 关键数据与证据（时间 / HTTP / Job ID） |
|---:|---|---|---|
| 1 | 短句聊天（首次按需冷加载 LLM） | **PASS** | HTTP 200，`21,371 ms`，回复 53 字；`inference_jobs` ID `82c4c908-15b6-4886-87ac-e451b71178cc`，模型 `Qwen/Qwen3.5-9B`（572 prompt / 35 completion / 607 total tokens） |
| 2 | 常识问答（热态推理） | **PASS** | HTTP 200，`1,716 ms`，回复 87 字（瑞利散射解释）；Job `b9bfd9bf-4861-4a45-8248-525e5f1123f4` |
| 3 | 多轮上下文记忆 | **PASS** | HTTP 200，`1,528 ms`，准确复述暗号 `"白兔蓝天 03。收到啦，这个暗号我记在小本本上了。"`（初版脚本按无空格字符串比对误报，人工及复核确认回复完全准确）；Job `28d104ba-63f6-4392-a390-0405c0afe1d2` |
| 4 | 新建独立会话无串扰 | **PASS** | HTTP 200，`1,311 ms`，独立会话仅 2 条消息，零 Session A 暗号泄露；Job `b0540ffe-abbb-4320-bc66-23995f354a5e` |
| 5 | 长文本生成 | **PASS** | HTTP 200，`3,341 ms`，生成 202 字完整中文段落；Job `c868082a-9c68-441e-8765-a9d5435f5e43` |
| 6 | 生成中主动点击停止（真实取消） | **PASS** | `POST /user/sessions/{sid}/messages/cancel` 返回 HTTP 200 `cancelled: true`（`5,143 ms`）；DB Job `3877141b-f11e-45b8-b56b-3c3f75ecd68b` 状态 `CANCELLED`、`error_code = JOB_CANCELLED`；取消后会话保留干净的 4 条交替记录 |
| 7 | 取消后继续生成（状态恢复） | **PASS** | HTTP 200，`714 ms`，回复 `"恢复正常。"`；Job `90bb3af1-8152-4402-9fdb-384a291e9323` |
| 8 | 页面刷新与消息排序稳定性 | **PASS** | 刷新后 6 条消息时间戳非递减，角色严格交替 `[user, assistant, user, assistant, user, assistant]` |
| 9 | 切换历史会话恢复 | **PASS** | 切回 Session A 完整恢复 6 条交替消息，界面准确显示暗号内容 |
| 10 | 真实 TTS 语音合成 | **PASS** | `POST /user/sessions/{sid}/messages/{mid}/speech` HTTP 200，`71,124 ms`，真实模型 `Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` 生成 3 段 WAV（约 `789,975` / `841,005` / `329,175` B） |
| 11 | 真实多段语音播放与切段 | **PASS** | Playwright 在真实网页点击播报，生成 146 字回答的 2 段真实音频（`54,929 ms`，第 1 段 `21.18 s`），状态标签 `<span role="status">` 从 `语音进度：第 1 / 2 段` 自然推进至 `语音进度：第 2 / 2 段`（`paused: false`，`currentTime: 0.612 s`，切换到第 2 段独立 `blob:` URL） |
| 12 | **真实点击 `停止语音` 按钮**（第 2 段停止→归零回第 1 段→重复点击→重新播放） | **PASS** | **全程使用真实 Playwright `stopBtn.click()`（未使用 `audio.pause()` 替代）**：<br>• 第 2 段播放中点击 `停止语音` → 状态立即变为 `语音进度：第 1 / 2 段`，`paused: true`，`currentTime: 0`，`src` 切回第 1 段 `blob:` URL；<br>• 再次点击 `停止语音` 并静置 1.5 s → 无报错、保持 `paused: true`、`currentTime: 0`、不自动切段；<br>• 再次点击播放 → 从第 1 段顺利播放，推进至 `0.615 s` |
| 13 | 用户态模型运行面板 `/user/model-runtime` | **PASS** | HTTP 200，真实展示 `NVIDIA GeForce RTX 5090`（`total_mib: 32607`、`used_mib: 19193`、`free_mib: 12909`）、Worker `r13-06-web-01` `ONLINE`、`Qwen3.5-9B`、`llm: READY`、`tts: REGISTERED` |
| 14 | 管理态 Worker 状态面板 `/admin/local-model/workers` & `/overview` | **PASS** | 均返回 HTTP 200；精确区分 `hostname: "r13-06-web-01"`（`status: "online"`、`vram_gb: 31.84`、`loaded_model: "Qwen3.5-9B"`、`capability_statuses: {"llm.inference": "running", "tts": "available"}`）与历史未连线节点 `rtx5090-01`（`status: "offline"`） |
| 15 | 跨用户会话隔离 | **PASS** | 临时 `viewer` 账号读取 `admin` 会话返回 HTTP `404` |

> **说明**：云端为无声卡的 Linux headless Chromium 环境，Playwright 已完整验证 `SpeechPlayer` 的 DOM 按钮事件、`HTMLAudioElement` 状态机（`paused`、`currentTime`、`src` 切换与归位）和真实多段 WAV 解码推进；物理扬声器/耳机声学输出连续性与听感仍需 Windows 端按 `04-WINDOWS-HANDOFF.md` 补验。

---

## 4. Chapter 13 持续 15 分钟云端-Windows 长稳联调（Soak Test）

- **测试窗口（系统时钟 UTC）**：`2027-01-01T02:33:08Z` → `2027-01-01T02:48:38Z`（总时长 **930.0 秒 / 15 分 30 秒**）
- **调度模式**：15 个连续周期（~每分钟 1 轮），双独立会话（Session A / Session B）交替进行短/长 `LOCAL_ONLY` LLM 推理、2 轮真实多段 TTS 按需加载与释放、周期内 Playwright 页面刷新重连、心跳与显存连续采样，以及补充真实 UUID 取消+恢复专项验证。

### 4.1 汇总指标

| 指标 | 实测值 | 达标判定 |
|---|---|---|
| 持续运行时间 | **930.0 s（15.5 分钟）** | 达标（≥ 15 分钟） |
| 心跳与健康检查采样 | **15 / 15 次** `worker_online: true`、`health/ready` HTTP 200、`model-runtime` HTTP 200、`workers` HTTP 200 | **100% 在线（0 次离线）** |
| HTTP 500 次数 | **0** | 达标 |
| 主循环 LLM 推理请求 | **16 / 16 次 HTTP 200**（全部 `provider: "gpu-pool"`） | **100% 成功** |
| LLM 端到端耗时 | `min = 637.2 ms`、`median = 1,040.0 ms`、`p95 = 2,254.2 ms`、`max = 2,258.9 ms` | 稳定无漂移 |
| 真实 TTS 语音合成 | **2 / 2 次 HTTP 200**（Cycle 4 `47,701.6 ms` 2 段；Cycle 12 `42,310.3 ms` 2 段） | **100% 成功** |
| 显存（VRAM）稳定性 | LLM 常驻稳定在 `19,194–19,203 MiB`；TTS 按需加载峰值 `24,691 MiB`（Cycle 5）与 `24,545 MiB`（Cycle 13），完成后自动释放回 **`19,194 MiB`** | **无显存泄漏** |
| 周期内 Playwright 页面刷新（Cycle 11） | 双会话均完整可见、`RTX 5090` 正常显示、Console Errors = `[]` | **PASS** |
| 结束时消息对账（Session A & B） | Session A：20 条消息，严格有序、角色交替；Session B：14 条消息，严格有序、角色交替 | **无丢消息、无乱序、无重复** |
| 数据库 `inference_jobs` 对账（含同时段专项取消验证） | `r13-06-web-01`：`qwen-test` `SUCCEEDED=19`、`CANCELLED=1`；`tts-test` `SUCCEEDED=4`（其余 Worker = 0） | **100% 路由至真实本地 RTX 5090** |

### 4.2 长稳期间主动取消专项核实

- **客观记录**：主 Soak 脚本 Cycle 9 调用了错误的测试路径 `POST /user/sessions/{sid}/cancel`（返回 `404 Not Found`，该轮并发长推理自然以 HTTP 200 完成，随后的恢复请求 `637.2 ms` 返回 HTTP 200）。
- **同期补充真实验证**：在 Soak 运行期间（Cycle 11–12 间隙），立即对真实取消端点 `POST /user/sessions/{sid}/messages/cancel`（携带合规 UUID `generation_id = b697c34d-e046-4916-ac60-2bc361a32846`）执行了并发长文本生成中的真实取消：
  - `POST /messages/cancel` 返回 **HTTP 200**（`11.9 ms`，`cancelled: true`）；
  - 正在执行的生成请求在 `1,634.1 ms` 时收到 **HTTP 503 `{"detail": "Generation was cancelled"}`** 并被立即终止，数据库对应作业记录为 `CANCELLED`；
  - 紧随其后的恢复请求在 **`832.2 ms`** 返回 **HTTP 200**，回复 `"已恢复"`，未造成后续请求卡死或模型异常。

### 4.3 清理与最终状态复核

- 测试结束后所有临时会话、临时测试用户及临时 `auth_sessions` 均已清除：
  - `users` 表仅保留原有 `admin`（未修改密码）；
  - `r13-06-web-01` 仍为 `ONLINE`（最新心跳 `2027-01-01 02:48:50Z`）；
  - `/health/ready` 维持 `status: "ready"`、`database: "ok"`、`persona: "ok"`、`local_llm: "ok"`、`worker_pool: "ok"`、`tts: "ok"`、`external_llm: "not_configured"`。

---

## 5. Chapter 14 账号、UX 与安全基线检查结果

- **端口与网络隔离**：Core（`127.0.0.1:25216`）与 Nginx（`127.0.0.1:25217`）均仅绑定本机回环地址；旧 T09 / R12B / R12C / R13-test 容器及数据零变更。
- **凭据与权限**：`/proj/wm/staging/r13-06-cloud/credentials/` 目录权限 `700`，凭据文件权限 `600`。
- **安全边界开关**：`ENABLE_DEV_AUTH=false`、`WEB_ALLOW_EXTERNAL_ANALYSIS=false`、`QQ_OUTBOUND_ENABLED=false`、`QQ_CHAT_MODE=LOCAL_ONLY`、`external_llm=not_configured`。
- **已识别待办（详见 `03-REMAINING-ISSUES.md`）**：
  - **P1**：`APP_ENV=test` 且 `ALLOWED_HOSTS` 包含 `testserver`（正式对外上线前需切换生产值）；`admin-password.txt` 与库内 `admin` 哈希不一致（遵循规则本轮未重置，需运维确认后统一切换）。
  - **P2**：历史 `.bak` / 未使用 `worker-token.txt` 文件清理；Nginx `access_log off`；仅管理员可见界面仍保留少量 `T09-*`/`R12-*` 历史开发文案与禁用占位按钮（普通 `viewer` 不可见）。
