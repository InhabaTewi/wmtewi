# WMTEWI R13-03 集成验收报告

> 核心目标：让未梦现有的本地模型、线上模型、云端 Core、Windows Worker、Web 和 QQ 真正连接起来，而不是继续分别验证单个模块。

- 分支：`feature/wmtewi-r13-03-integration`（基线 `df9f208` = R13-02）
- 代码工作区：`D:/AIGC/wmtewi-r13-01-sync-a67cee7`
- 报告语言：简体中文
- 日期：2026-12-29

## 0. 结论摘要

| 验收项 | 代码 | 离线测试 | 真实联调 | 结论 |
|---|---|---|---|---|
| A. Core↔Worker↔本地 Qwen↔Web | PASS | PASS | NOT_RUN | 代码就绪，真实跨主机联调被基础设施阻塞 |
| B. EXTERNAL_ONLY 外部模型 | PASS | PASS | NOT_RUN | 代码就绪，真实外部调用被云端部署阻塞 |
| C. HYBRID_AGENT 混合智能体 | PASS | PASS | NOT_RUN | 代码就绪，真实联调被云端部署阻塞 |
| D. QQ 真实聊天 | PASS | PASS (19) | NOT_RUN | 代码就绪，真实聊天被 NapCat 缺失阻塞 |
| E. 长文本分段 TTS | PASS | PASS | NOT_RUN | 代码就绪，真实语音被非提升 Worker 阻塞 |

**重要说明**：本报告严格遵守“不得以 MOCK 冒充 PASS”的原则。所有“真实联调”项均因**可明确列举的基础设施阻塞**而标记为 `NOT_RUN`，不包含任何伪造的本地/外部模型结果。代码实现与离线测试均已通过真实断言验证（见下文证据）。

## 1. 代码与离线测试基线（全部 PASS）

### 后端测试

- 运行方式：`D:/AIGC/wmtewi/.venv/Scripts/python.exe -m pytest`
- 结果：`256 passed, 30 failed`
- 30 个失败**全部**集中在 `test_r12c_*` 与 `test_windows_desktop_agent.py`，失败原因为工作区 venv 缺少 `pywinauto` / `pywin32`（`ntsecuritycon`）等 Windows 桌面自动化依赖（`ModuleNotFoundError`），与 R13-03 改动**无关**，属既存环境缺口。
- R13-03 相关测试（`test_web_pool_chat.py`、`test_qq_channel.py`、`test_gpu_tts_provider.py`）**37 passed**，全部通过。

### 前端测试

- `npm run typecheck`：退出码 0（`tsc -b` 通过）。
- `npm test`（vitest）：`36 passed (36)`，11 个测试文件全部通过。
- Playwright E2E（`apps/web/e2e/chat-runtime.spec.ts`）覆盖三模式切换、外部分析授权、语音进度/取消、移动端 390px 播放等。

### 本次改动范围

```
 apps/control_api/web_models.py | 110 ++++++++----   # 长文本分段语音端点
 apps/web/src/App.tsx           |   2 +-             # 跨主机错误提示
 apps/web/src/ChatRuntime.tsx   |  38 ++++++----      # 分段播放/进度
 apps/web/src/api.ts            |  14 +++++--        # 分段响应类型
 apps/web/src/api.test.ts       |   9 ++---
 apps/web/src/useChatRuntime.ts |  15 +++++--        # 分段状态机
 tests/test_web_pool_chat.py    |  58 +++++++++++++-- # 分段/重试测试
 tests/test_qq_channel.py       | (新增) 19 测试      # QQ 通道全链路
```

## 2. 验收 A — Core ↔ Worker ↔ 本地 Qwen ↔ Web

**代码状态：PASS**。R13-02 基线已实现“鉴权 Web Chat 与语音经按需 GPU Worker 路由”（`web_models.py`、`pool_chat.py` 的 `WebChatRouter`、`pool_worker.py`、`scripts/gpu_chat_worker.py`）。R13-03 在其上扩展长文本分段语音与前端能力。

**离线测试：PASS**。`tests/test_web_pool_chat.py` 覆盖三模式路由、Worker 心跳/队列/显存摘要、语音端点鉴权与本人会话边界。

**真实联调：NOT_RUN**。阻塞项：

1. **云端 Core 未部署 R13 代码**：Aliyun `inaba-core`（镜像 `localhost/inaba-core:277fda1`，创建于 2026-10-02）**未**设置 `WEB_POOL_WORKER_ID`，也不含 R13-02/R13-03 代码；当前无已授权的 R13 云端测试 Core。
2. **Worker 要求非提升会话**：`scripts/gpu_chat_worker.py` 在 `current_token_identity()[1]` 为真时抛出 `NON_ELEVATED_WORKER_REQUIRED`。本次 VS Code 集成终端为**提升（管理员）**会话，无法直接运行 Worker。这是项目既有的安全边界，不应绕过。

## 3. 验收 B — EXTERNAL_ONLY 外部模型

**代码状态：PASS**。`WebChatRouter`（`packages/providers/pool_chat.py`）的 `EXTERNAL_ONLY` 模式仅使用 Core 已有外部 Provider；`web_allow_external_analysis` 门控与外部密钥读取路径齐全（`packages/persistence/config.py` 的 `external_llm_api_key` / `external_llm_base_url` / `external_llm_model`）。

**离线测试：PASS**。路由选择、未授权外部分析返回 403、其他用户点播返回 404 等均有定向测试覆盖。

**真实联调：NOT_RUN**。阻塞项：云端 Core 未部署 R13 代码（同 A）。外部密钥在云端 `inaba-core` 上**已配置**（`LLM_API_KEY` 存在，仅确认存在性，值不记录、不打印、不外泄）。由于 R13 Web 路由未部署到云端，`EXTERNAL_ONLY` 真实路径尚未端到端执行。

## 4. 验收 C — HYBRID_AGENT 混合智能体

**代码状态：PASS**。`HYBRID_AGENT` 先确认本地可用；仅在 Core 打开 `WEB_ALLOW_EXTERNAL_ANALYSIS` 且用户勾选时，才将当前问题发往外部分析（不附带人格、历史或私有记忆），最终回复始终来自本地 Qwen。

**离线测试：PASS**。混合模式路由、授权/未授权切换、外部分析开关等有定向测试覆盖。

**真实联调：NOT_RUN**。阻塞项：云端 Core 未部署 R13 代码（同 A）+ 本地 Worker 需非提升会话（同 A）。

## 5. 验收 D — QQ 真实聊天（NapCat / OneBot）

**代码状态：PASS**。QQ 通道完整实现于 R13 分支：
- 入站 Webhook：`/channels/qq/onebot/events`（`apps/control_api/main.py`）。
- 鉴权：`require_qq_channel_authorization`（Bearer token，`compare_digest`，未配置即 401）。
- 适配：`onebot_to_channel_message`（忽略非消息/无 group_id 群消息；拒绝 `[CQ:` 与混合非文本段；构建 `private:{user}` / `group:{gid}:user:{uid}` 会话键）。
- 处理：`QQChannelService.process`（ChannelEvent 去重、未知用户落库、`qq:` 会话、`qq-default` 人格绑定、`ChatService` 调用、出站发送）。
- 出站：`NapCatHttpQQOutboundSender`（`send_private_msg` / `send_group_msg`，超时/HTTP/连接错误映射）。
- 三模式路由：走服务端全局 `LLM_PROVIDER_MODE`（`cloud` / `local_worker` / `prefer_local_with_cloud_fallback`），与 Web 每请求 `ChatMode` 不同。

**离线测试：PASS**。新增 `tests/test_qq_channel.py` **19/19 通过**，覆盖适配器（私聊/群聊/名片/CQ 拒绝/空白/拼接/混合段拒绝）、出站（成功/超时/HTTP/连接错误）、鉴权（未配置/缺头/服务令牌/不匹配/匹配）、端到端+去重。

**真实联调：NOT_RUN**。阻塞项：本机未安装/未运行 NapCat（无 node/NapCat 进程，仅 `QQ.exe` 监听 `127.0.0.1:4301`，无 OneBot HTTP 端口 3000/3001/6099/5700）。需要安装 NapCat 并配置 `QQ_NAPCAT_API_BASE_URL` / `QQ_NAPCAT_ACCESS_TOKEN`。

## 6. 验收 E — 长文本分段 TTS

**代码状态：PASS**。`apps/control_api/web_models.py`：
- `segment_speech_text(text, max_chars=100)`：按句末 → 软停顿 → 硬切分三级策略切分，保持顺序与标点，仅单段超长时硬切。
- `SPEECH_SEGMENT_RETRIES = 2`：仅重试失败段。
- 端点返回 `SpeechSegmentsResponse`（`segments` + `count`），逐段合成，不再对超长文本返回 422。

前端（`useChatRuntime.ts` / `api.ts` / `ChatRuntime.tsx`）支持分段顺序播放、语音进度、移动端手动播放、会话切换取消。

**离线测试：PASS**。`test_web_pool_chat.py` 新增分段测试（短文本原样、句末切分、无标点硬切、顺序与标点保持、仅失败段重试），全部通过。

**真实联调：NOT_RUN**。阻塞项：真实 Qwen 回复 + TTS 合成需运行非提升 Worker 加载模型（同 A 阻塞项 2）。

## 7. 阻塞项与解除步骤（详见《R13-03 待验证清单》）

| # | 阻塞项 | 解除条件 | 关联验收 |
|---|---|---|---|
| 1 | 云端无 R13 测试 Core | 在 Aliyun 以授权测试身份构建/运行含 R13 代码、设置 `WEB_POOL_WORKER_ID` 的测试 Core，不触碰 `inaba-core` 生产 | A/B/C |
| 2 | 当前终端为提升会话 | 在**非提升** Windows 会话运行 `gpu_chat_worker.py`（见清单命令） | A/C/E |
| 3 | NapCat 未安装 | 安装 NapCat + 登录 QQ + 配置 `QQ_NAPCAT_API_BASE_URL`/`QQ_NAPCAT_ACCESS_TOKEN` | D |

## 8. 交付物

- 本报告：`WMTEWI-R13-03-ACCEPTANCE-REPORT.md`
- 待验证清单与解除手册：`WMTEWI-R13-03-PENDING-VERIFICATION.md`
- 代码改动：`apps/control_api/web_models.py`、`apps/web/src/*`、`tests/test_web_pool_chat.py`、`tests/test_qq_channel.py`
