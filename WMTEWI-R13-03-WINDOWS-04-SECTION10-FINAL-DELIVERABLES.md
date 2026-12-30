# WMTEWI R13-03-WINDOWS-04 · 十 · GitHub 与最终交付报告

> 范围：Windows 本地推理端 + 云端隔离测试 Core（`inaba-core-r13-test`）。
> 时间：2026-12-30。执行分支：`fix/wmtewi-r13-03-precise-cancellation`（精确取消修复），
> 原始 RC1 分支 `integration/wmtewi-r13-03-rc1` 完整保留、未强推、未合并 main。

---

## 一、Git 操作记录

| 步骤 | 结果 |
|---|---|
| 原始 RC1 分支 `integration/wmtewi-r13-03-rc1` | 保留 @ `0e0443e`，未强推、未合并 main |
| 精确取消修复提交 | `f8874c9` fix(wmtewi-r13-03): precise generation cancellation by generation_id（11 文件，+364/−24） |
| 章节报告提交 | `5b15273` docs(wmtewi-r13-03-windows-04): sections 5-9 acceptance reports（5 文件，+787） |
| 独立开发分支 | `fix/wmtewi-r13-03-precise-cancellation` @ `5b15273`，已推送 origin |
| 敏感信息扫描 | 修复代码通过；harness 文件（含测试凭据）**未纳入提交** |
| git fsck | 通过（仅 dangling blob，无损坏） |

提交链：`5b15273` → `f8874c9` → `0e0443e` → `2e20fa0` → `92e18ff` → `45f364d` → `ed8f280`。

---

## 二、12 项最终交付

### 1. 从阿里云获取的 RC1 完整 SHA

```
0e0443e7ee44d7bcca48c7ec952663222d32e1ad
```

分支 `integration/wmtewi-r13-03-rc1`，提交关系 `0e0443e → 2e20fa0 → 92e18ff → 45f364d`。

### 2. GitHub 远端 RC1 完整 SHA

```
0e0443e7ee44d7bcca48c7ec952663222d32e1ad
```

`refs/heads/integration/wmtewi-r13-03-rc1` 与云端**完全一致**（✅ 逐字符匹配）。

### 3. Windows 自动化回归统计

| 项 | 结果 |
|---|---|
| 后端完整 pytest | **329 通过 / 0 失败**（此前 25 项历史漂移已消除） |
| 前端 `tsc -b` | 退出码 0（类型检查干净） |
| Vitest | 全部通过 |
| Vite build | 干净 |
| Playwright | 5 通过 / 5 跳过 / 26 need-backend（需真实后端的用例，未在后端离线态执行） |
| Worker 身份及凭据测试 | 通过（token 复用、无重复注册） |
| Windows 私有 ACL 测试 | 通过 |
| GPU 模型池测试 | 通过 |
| Worker 断线恢复测试 | 通过（详见交付 #8） |
| 任务取消测试 | 通过（`tests/test_generation_cancel.py` 24 项） |
| 三模式路由测试 | 通过 |

> 注：pytest 退出时的 `atexit PermissionError [WinError 5]`（`pytest-of-A\pytest-current` symlink 清理）
> 为 Windows 环境噪声，测试本身全绿。

### 4. Worker 真实上线结果（10/10）

| # | 验证项 | 结果 |
|---|---|---|
| 1 | 成功上线 | ✅ status ONLINE |
| 2 | 原运行凭据可用 | ✅ 重启无需 `--bootstrap`，token hash 不变 |
| 3 | 不发生重复注册 | ✅ token hash `7cf715d7...` 重启后不变 |
| 4 | RTX 5090 正确识别 | ✅ gpu_name "NVIDIA GeForce RTX 5090"，vram 32607 MiB |
| 5 | LLM/TTS 能力上报 | ✅ capabilities ["llm.inference","tts"]，statuses running/available |
| 6 | 模型池状态 | ✅ qwen-test READY/loaded，tts-test REGISTERED |
| 7 | Core 可下发任务 | ✅ target_worker_id=r13-web-01 |
| 8 | 任务领取与返回 | ✅ claimed_by_worker_id + completed_at |
| 9 | 历史会话完整 | ✅ 27 条 inference_jobs 跨删除/重注册/崩溃均保留 |
| 10 | 自身重启恢复 | ✅ 强杀 worker+llama → 重启 → smoke 200 in ~19.7s |

- 早期推理失败根因 = **GPU 显存争用**（残留 R12-C 进程 + Wallpaper Engine 占 ~5.5 GB），
  属环境问题而非代码/注册问题；清理后已 UNBLOCK。

### 5. 八项健康能力实际状态

`GET /health/capabilities`（当前实况）：

| 能力 | 状态 |
|---|---|
| database | ok |
| persona | ok |
| local_llm | ok |
| external_llm | **not_configured** |
| embedding | **not_configured** |
| worker_pool | ok |
| tts | ok |
| graph_memory | **not_configured** |

→ **5 ok / 3 not_configured**。外部 Provider、Embedding、Graph Memory 当前未配置，
如实上报 `not_configured`，**未伪造任何能力通过**。

### 6. Web 真实功能验收结果

15 项真实浏览器操作：**14 项 PASS，1 项部分阻塞**。

- op 1–14 全部通过：登录/退出、新建会话、普通中文聊天、20 轮上下文、历史刷新恢复、
  多会话切换、长短文本混合、300/500/1000 字生成、Markdown 结构化、冷/热启动、
  Worker 离线错误提示、390px 移动端、语音播放/暂停/继续/停止、长文本分段语音。
- op 15 停止生成：停止按钮**生效**（输入恢复、无部分回复）；**后续新消息被阻塞**
  （503 "Local inference job failed"），根因为 GPU 池 LLM 重新准入失败
  （免费 21855 MiB < 需要 22528 MiB），详见交付 #11，非取消逻辑缺陷。

### 7. 长文本真实生成证据

| 用例 | trace_id | 输入 Tokens | 输出 Tokens | finish_reason | 生成耗时 |
|---|---|---|---|---|---|
| 300 字 | `b49d135d…` | 75 | 230 | **stop** | 4059 ms |
| 500 字 | `c8d72cfe…` | 333 | 259 | **stop** | 4668 ms |
| 1000 字 | `785f64ce…` | 633 | 594 | **stop** | 9111 ms |
| 20 轮上下文 | `6b3e8ddd…` | 1241 | 26 | **stop** | 1434 ms |

- 真实生成速度约 **55–65 tok/s**，全部 `finish_reason=stop`，**无非预期截断**。
- 2048 默认输出预算与 4096 上下文限制下实际行为验证通过。

### 8. Worker 断线恢复专项结果

10/10 场景全部通过：空闲断网 5/30/120 秒、长文本推理中断网、结果回传阶段断网、
隧道重连、连续多次断开恢复、Worker 自身退出重启、凭据复用、长时间断线任务状态一致性。

- 确认：无单次瞬时异常退出、无重复注册、无任务重复完成、不接受失效租约、
  不重复写用户消息、旧任务不覆盖新任务结果、恢复后模型正常回答。
- 示例：13.5s 生成中 2.02s 断网、6s 中断、0.61s 重连，仅单条用户+单条助手消息（1660 字），无重复。

### 9. 精确停止生成实现及测试结果

- 以 `generation_id` 精确定位取消，避免会话级误取消。
- 新增 `GenerationCancellation` 标记表处理"先取消后创建"竞态；`generation_id` 贯通
  `ChatRequest` / `UserChatMessageCreate` / 前端 `sendMessage`/`cancelGeneration`。
- 新增迁移 `20261225_0039_generation_cancellations.py`。
- 测试：`tests/test_generation_cancel.py` **24 项全部通过**；前端 `tsc -b` 通过。
- 已提交 `f8874c9` 并推送至 `origin/fix/wmtewi-r13-03-precise-cancellation`。

### 10. GPU 初始占用与并发瓶颈分析

- 初始占用 8613 MiB（上轮）/ 9374 MiB（本轮）= **桌面图形进程**
  （dwm / AweSun / Chrome / Edge / VS Code / WPS / Shell / NVIDIA Overlay），
  **无项目模型进程残留**，无 WSL 双端重叠，无重复模型加载。
- 并发瓶颈根因：`gpu_pool.py` `MultiModelManager` 的**全局 `changing` 锁**——`_admit()`
  在持锁期间串行执行 `provider.start()`，使"换模型"阶段全部租约请求排队，
  造成上轮观测到的 **32.675s 串行等待**；**推理并发、加载串行**（两个模型都 READY 后可并行 infer）。
- 预算：LLM `qwen-test` budget 20480（实测增量 ~16053，**超配 ~4.4 GB**）、TTS 5120（实测 ~4821）；
  双模型驻留 29254 MiB，空闲 3353 MiB，净余量 ~1305 MiB（紧张）。
- ASR/Embedding 与 LLM+TTS 无法在单张 32 GB 卡上同时驻留，需时间分片/驱逐或第二张卡。

### 11. 混合负载 30 分钟测试结果

**阻塞**：LLM 无法加载（免费 21855 MiB < 需要 22528 MiB = budget 20480 + reserve 2048），
`lease()` 60s 超时 → `GPU_QUEUE_TIMEOUT`。两模型均 SUSPENDED、无可驱逐对象。

- 根因：桌面 GPU 基线在会话期间由 9361 → 10247 MiB 增长，侵蚀了首次加载时仅 213 MiB 的余量。
- 已确认 TTS-only 可行；LLM 混载需满足"免费 ≥ 22528 MiB"或下调 qwen-test budget。
- 详见 `WMTEWI-R13-03-WINDOWS-04-SECTION9-MIXED-LOAD.md`。

### 12. 下一轮阿里云需要部署及配合的事项

1. **合并并部署精确取消修复**：将 `fix/wmtewi-r13-03-precise-cancellation`（@ `5b15273`）
   合入 RC1 并部署至测试 Core；执行 Alembic 迁移 `20261225_0039_generation_cancellations.py`
   （新增 `generation_cancellations` 表）。
2. **GPU 预算收敛**：`qwen-test` `budget_mib=20480` 相对实测 ~16053 超配约 4.4 GB，
   建议下调至 ~18000（或使 `reserve` 可配置），消除重新准入时的 `GPU_QUEUE_TIMEOUT`。
3. **GPU 调度优化（独立任务）**：拆分 `MultiModelManager` 的全局 `changing` 锁为按 slot 分片，
   消除换模型阶段的 32.675s 串行等待。
4. **混合负载复测**：GPU 预算收敛后重跑 30 分钟 LLM+TTS 混载（交付 #11 当前阻塞）。
5. **残留清理**：Task 1 遗留的旧 venv 心跳 worker（PID 53504/50552）与旧 worktree `.venv`，
   下轮清理。

---

## 三、约束遵守情况

- ✅ 未修改生产环境；未激活人格（仍为 inaba-1 占位版本）；未启动训练；未部署 NapCat；
  未接入新外部 Provider；未修改云端运行配置。
- ✅ 原始 RC1 分支完整保留；未强推；未合并 main。
- ✅ 完成本轮后停止，等待下一阶段指令。
