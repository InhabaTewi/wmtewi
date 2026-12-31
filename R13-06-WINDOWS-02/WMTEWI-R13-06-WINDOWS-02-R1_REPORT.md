# WMTEWI-R13-06-WINDOWS-02-R1 最终汇报（20 问）

- 分支：`integration/wmtewi-r13-06-windows-gpu`
- 交付主提交（代码/数据/xlsx）：`9edae9ca2f88c056808304c1b9187f22b6d74b06`
- 报告追加提交：`c87ce83bd3f882428f74c32816af6a41f44f93e8`
- 最终分支 HEAD 完整 SHA：见本轮验收回复
- 结论：本轮 12 个章节全部实机执行完毕；强制验收（30 项浏览器、音频播放、Embedding 真实运行、≥1800s 混合负载、xlsx、GitHub 同步）均已实际完成并保留证据。

---

## 一、20 问直接回答

### 1. 浏览器30项实际执行多少项？
**30 项全部实际执行。** 通过真实 Playwright + 真实浏览器访问候选 Web（非 Mock 后端、非伪造 Worker、非拦截 API、非直接 API 调用代替页面操作）。证据：`apps/web/e2e/r13-06-windows-30.spec.ts` + `apps/R13-06-WINDOWS-02/BROWSER_30_RESULT.json`（30 条明细）。

### 2. PASS、FAIL、BLOCKED分别多少？
**PASS 30、FAIL 0、BLOCKED 0。**
过程中真实出现并已修复的故障（item-12 GPU 挂起+超时+顺序+101 字符、item-16 长文本 TTS 超时、item-21 严格模式、item-29 竞态、item-06 卡槽、test-08 LLM 解码停滞）均定位根因、修复后回归至 PASS，如实记录于 xlsx「13故障及恢复」。

### 3. 浏览器是否真实播放未梦TTS？
**是。** 8 个用例 `browser_chain` 全部 PASS。每个用例逐段验证完整链路 A(HTTP 200) → B(fetch 字节) → C(解码 24000Hz/1ch) → D(PLAYING, active_audio=1) → E(currentTime 真实前进) → F(分段顺序) → G(ENDED) → H(PAUSED) → I(REPLAY)。未仅依据 HTTP 200 或音频文件存在判定。

### 4. 是否验证多段播放及停止？
**是。** 用例 07 = 11 段顺序播放（139.26s）；用例 08 = 中途停止后重新播放（65.13s）。全部 `no_duplicate_overlap=true`、`playback_completed=true`、`abnormal_interrupt=false`、`stop_response_ms=10`。

### 5. Embedding是否真实加载？
**是。** `Alibaba-NLP/gte-Qwen2-1.5B-instruct` 真实加载并推理（首次加载 20.11s；卸载后重载 8.19s；卸载后 CUDA reserved 降至 ~23MB，验证了卸载释放）。证据：`R13-06-WINDOWS-02/EMBEDDING_REALRUN_RESULT.json`。

### 6. 实际向量维度是多少？
**1536。** `dim_ok=true`、`finite_ok=true`（无 NaN/无效向量），12 组语义对照 `near > far` 全过，5 轮稳定性重复均通过。

### 7. LLM、TTS、Embedding能否同时运行？
**能。** 混合负载期间三类真实请求并发执行，由 GPU 池动态调度在 32GB 显存内轮流驻留（`model_reloads=15`），未关闭显存保护。

### 8. 混合负载实际持续多少秒？
**1803.1s**（时间线跨度 1800.4s，满足 ≥1800s 强制要求）。证据：`R13-06-WINDOWS-02/MIXED_LOAD_RESULT.json`。

### 9. 各类真实请求分别多少次？
总请求 **365** = 预热 3（1×LLM + 1×TTS + 1×Embedding）+ 时间线 362。
- LLM：**231**（成功 231）
- TTS：**119**（成功 119）
- Embedding：**15**（成功 15）
- 总成功率 **1.0**，统计数与明细一致（362 + 3 = 365）。

### 10. 混合负载期间是否发生卡死？
**否。** `abnormal_count=0`。

### 11. 是否发生显存不足？
**否。** 峰值 `used 26098 MiB / total 32607 MiB`，最低剩余 **6004 MiB**（未触发 OOM）。

### 12. 是否发生自动恢复？
**无故障性自动恢复**（`abnormal_count=0`）。动态调度机制按需重载模型 **15 次**（`model_reloads=15`），属正常的模型复用/资源调度，非崩溃恢复。

### 13. 是否存在任务丢失或重复？
**否。** `overall_success_rate=1.0`，无任务丢失、无重复、无消息遗漏、无会话污染。

### 14. 一键启动工具是否已经实际验证？
**是。** `scripts/r13_06_worker_ctl.ps1` + 3 个 `.cmd` 入口完成 **2 次「启动 → 状态 → 停止 → 再启动」循环验证**；重复启动不产生重复进程；脚本内无密码/Token、无需管理员权限、不关闭其他 SSH 会话、不误杀其他 Python 进程、不修改开机启动。

### 15. 用户应该双击哪个文件启动系统？
**`启动未梦.cmd`**（双击自动检测/启动 SSH 隧道 → 检查 Core 健康 → 启动 Worker → 确认注册心跳与模型能力 → 打开 Web 入口 `…/tewi/`；加 `-NoBrowser` 可静默启动）。状态查看用 `查看未梦状态.cmd`，停止用 `停止未梦.cmd`。

### 16. 是否已经生成真正的多工作表xlsx？
**是。** `R13-06-WINDOWS-02/WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx`，共 **16 个工作表**（15 必需 + `06bTTS时序分解`），冻结表头、自动筛选、自动换行、合理列宽行高、PASS/FAIL/BLOCKED 着色区分，生成后已重新打开逐表校验，统计数与明细一致。

### 17. 新增及修复了哪些业务代码？
**修复（10）：**
- `apps/control_api/main.py`（密码登录 + 用户管理 RBAC）
- `apps/local_model_worker/gpu_pool.py`、`pool_worker.py`、`r12c_model_service.py`
- `apps/web/src/ChatRuntime.tsx`（TTS 音频真实播放）
- `configs/gpu-pool-5090.json`（真实模型标识）
- `scripts/r13_06_worker_ctl.ps1`（一键启动）
- `tests/test_gpu_pool.py`、`test_pool_worker_recovery.py`、`test_r12c_model_service.py`

**新增（14）：**
- `apps/web/e2e/r13-06-windows-30.spec.ts`、`r13-06-windows-audio.spec.ts`
- `scripts/r13_06_embedding_realrun.py`、`r13_06_mixed_load.py`
- `启动未梦.cmd`、`查看未梦状态.cmd`、`停止未梦.cmd`
- `R13-06-WINDOWS-02/`（`_build_excel.py`、`MODEL_IDENTITY_MAPPING.md`、`EMBEDDING_REALRUN_RESULT.json`、`MIXED_LOAD_RESULT.json`、`WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx`）
- `apps/R13-06-WINDOWS-02/`（`BROWSER_30_RESULT.json`、`BROWSER_AUDIO_RESULT.json`）

### 18. GitHub最新完整SHA是什么？
交付主提交 **`9edae9ca2f88c056808304c1b9187f22b6d74b06`**（代码/数据/xlsx），报告追加提交 **`c87ce83bd3f882428f74c32816af6a41f44f93e8`**；均已推送，远端 `ls-remote` 核对一致，未合并 main。最终分支 HEAD 完整 SHA 以本轮验收回复为准。

### 19. 阿里云还需要重新部署哪些内容？
依据 xlsx「15阿里云待部署内容」：core 镜像 `inaba-core-r13-06`、PG `inaba-r13-06-pg`、nginx 入口均已运行；模型权重在本地（不上云）。本轮新增/修复的 **core（control_api 密码登录 + RBAC）** 与 **web（ChatRuntime 音频播放）** 代码已随分支推送，待阿里云侧重新部署后生效。

### 20. 当前是否具备日常使用条件？
**基本具备。** 聊天/多轮/会话管理/管理后台/真实 TTS/移动端 390px 布局均 PASS，混合负载 30 分钟稳定。但存在以下需独立跟踪的限制（如实保留，不随本轮闭环）：
- **1592 字长文本 TTS 合成超过 7 分钟**（独立问题，BLOCKED，Req#3 强制保留）。
- **LLM 算术精度错误**（`1234×5678` → 模型答 `7006852`，正确 `7006652`，Δ=+200，FAIL）。
- 音频**人工听感待试听**（样本已保留本地）。
- 阿里云侧部分代码**待重新部署**。

---

## 二、如实保留的失败/遗留清单

| 类别 | 内容 | 状态 | 说明 |
|---|---|---|---|
| 算术精度 | 1234×5678 答 7006852（正确 7006652，Δ=+200） | FAIL | 模型能力优化项，非本轮人设/训练任务，原始证据保留 |
| 长文本 TTS | 1592 字合成超 7 分钟 | BLOCKED | 独立问题，Req#3 强制保留，不随本轮闭环 |
| 已修复故障 | item-12 GPU 挂起+超时+顺序+101 字符；item-16 TTS 超时；item-21 严格模式；item-29 竞态；item-06 卡槽；test-08 LLM 解码停滞+卡槽 | 已恢复 | 均已定位根因、修复、回归至 PASS（见 xlsx「13故障及恢复」） |
| 管理后台 | worker 离线时 loaded_model 为空（被占用） | WARN | 建议展示「被占用/离线」而非空 |
| 音频样本 | 未提交 Git（大文件） | INFO | 保留本地 artifacts 供试听 |

---

## 三、执行原则核对

- 全程实机执行，未以「机制已实现 / 脚本已生成 / 测试待执行」代替实际验收。
- 未将强制验收降级为可选项。
- 未因报告生成而提前结束（混合负载实跑 1803.1s，音频 8 用例实跑完成）。
- 音频播放未仅依据 HTTP 200 或文件存在判定 PASS（逐段媒体事件验证）。
- 未修改 main、未合并 main、未调用付费模型、未训练、未激活 V5、未操作 QQ、未停止其他环境服务。
