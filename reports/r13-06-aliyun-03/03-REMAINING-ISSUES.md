# WMTEWI-R13-06-ALIYUN-03 遗留问题与已知边界（03-REMAINING-ISSUES）

> 本文档按优先级分类汇总本次云端联调、代码审查、真实 RTX 5090 端到端测试、账号/安全/UX 审计中确认的遗留问题与明确延后项。未做任何掩盖或弱化。

## P0（阻断级）

- **无新增 P0 阻断问题**。云端 R13-06 候选环境与 Windows RTX 5090 真实 Worker `r13-06-web-01` 已完成全链路 `LOCAL_ONLY` 文本推理、取消中断、多段 TTS 合成与停止重置、RBAC 权限隔离以及超过 15 分钟的持续通信验证。

## P1（高优先级：运维/稳定性/并发隐患，建议下一轮优先处理）

1. **候选环境 `admin-password.txt` 与数据库 `admin` 哈希不一致（运维凭据漂移）**
   - **现象**：经容器内 `packages.auth.passwords.verify_password` 核验，`/proj/wm/staging/r13-06-cloud/credentials/admin-password.txt`（18 字节，权限 `600`）与 `users` 表中 `admin`（`04f8f88c-d8b2-4476-bb84-2c263d966b41`）的 `pbkdf2_sha256` 哈希不匹配（`verify_exact: False`）。
   - **处置**：遵循「绝不擅自重置 `admin` 密码」纪律，本次保持现状未修改。
   - **建议**：由运维确认 `admin` 真实有效密码，同步或安全清理过期的 `admin-password.txt`，避免后续排障或交接误用。
2. **Windows 侧 `r12c_model_service.py` 超时强停未同步 `MultiModelManager` 槽位状态与 `_active_client` 并发访问**
   - **位置**：`apps/local_model_worker/r12c_model_service.py:217-223`（Windows 侧负责文件，阿里云侧本次不越界修改）。
   - **风险**：当 `httpx.TimeoutException` 触发时，代码在 `MultiModelManager.condition` 锁之外直接调用 `self.force_stop()`，未同步更新 `slot.state`，可能导致槽位残留 `loaded=True` 或后续触发 `GPU_RELEASE_UNCONFIRMED -> FAILED`；同时推理线程与取消线程对 `_active_client` 缺少同步保护。
   - **建议**：移交 Windows 侧修复（见 `04-WINDOWS-HANDOFF.md`）。
3. **候选环境 Core 容器环境变量 `APP_ENV=test` 与 `ALLOWED_HOSTS` 包含 `testserver`**
   - **现象**：`inaba-core-r13-06` 当前运行参数仍携带 `APP_ENV=test`、`ALLOWED_HOSTS=localhost,127.0.0.1,testserver,inaba-r13-06-pg`（`ENABLE_DEV_AUTH=false` 已正确关闭，未开放开发免密登录）。
   - **建议**：进入正式灰度/生产切流前，将 `APP_ENV` 调整为 `staging`/`production` 并移除 `testserver`。

## P2（中优先级：体验与运维整洁度）

1. **数据库历史僵尸 Worker 记录 `rtx5090-01` 仍保留在 `worker_nodes` 表**
   - **现象**：`worker_nodes` 中 `rtx5090-01` 原始字段 `status='ONLINE'`、`last_heartbeat_at='2026-12-31 23:55:40+00'`。
   - **现状**：本次 Core 已通过 `resolve_effective_worker_status` 与心跳超时机制，在 `/admin/overview`、`/admin/local-model/workers`、`/admin/local-model/overview`、`/user/model-runtime` 中将其统一正确识别并展示为 `OFFLINE`（`1/2 在线`），不影响业务调度。
   - **建议**：后续运维维护窗口可将其标记禁用或归档清理，使管理后台列表仅保留真实节点 `r13-06-web-01`。
2. **后台管理页面存在少量历史阶段代号与禁用占位按钮（未影响核心聊天体验）**
   - **详情**：
     - `MemoryWorkspace.tsx` / `MemorySafeEditPanel.tsx` 含有 `T09-11D-3`、`T09-11D-4`、`T09-11D-5` 字样及若干置灰按钮；
     - `SearchConsole.tsx` 含有 `T09-11F-2`、`T09-11F-3`、`仅模拟` 及置灰按钮；
     - `R12ReviewView.tsx`、`R12PreferenceConsole.tsx`、`DesktopAgentView.tsx` 顶部 eyebrow 仍保留 `R12-A` / `R12-B` / `R12-C` 阶段编号；
     - `LocalModelConsole.tsx` 的训练页仍挂载 `/admin/local-model/training-jobs/{id}/advance-mock` 演示按钮。
   - **现状**：普通用户（`viewer`）完全不可见这些管理员页；建议后续 UI 迭代中对管理员侧历史阶段编号与 mock/disabled 入口做统一收敛或明确标注「实验/规划中」。
3. **Web Token 存储在 `localStorage` 且无 HttpOnly Cookie 隔离**
   - **现状**：当前 Web 前端使用 `localStorage['inaba.web.access_token']` + `Authorization: Bearer`。在仅通过 SSH 隧道本机访问的候选环境下风险可控；若未来开放公网 HTTPS 域名，建议评估 `HttpOnly; Secure; SameSite=Lax` Cookie + CSRF 防护以及 CSP 响应头。
4. **候选目录遗留历史 `.bak` 配置文件与多余令牌文件**
   - **位置**：`/proj/wm/staging/r13-06-cloud/credentials/core.env.bak`、`worker-token.txt`（未挂载，实际挂载的是 `worker-token.real.txt`）、`/proj/wm/staging/r13-06-cloud/config/nginx-r13-06.conf.bak*`。
   - **现状**：`credentials/` 目录权限 `700`、文件权限均为 `600`（`root:root`），无泄露风险；建议后续统一清理未使用的 `.bak` 和旧 `worker-token.txt`。
5. **Nginx 访问日志关闭（`access_log off`）**
   - **现象**：`/proj/wm/staging/r13-06-cloud/config/nginx-r13-06.conf` 当前配置 `access_log off;`。后续排障审计若需追踪前端请求，可按需开启滚动日志。

## P3 / 明确保留的已知能力边界（来自 Chapter 16，不作为本次阻塞项）

以下项目属于当前阶段明确保留的已知限制，将在后续版本按计划演进：

1. **超长文本 TTS 超时（≥1592 字）**：当前非流式长文本整包 TTS 容易超过单次请求/推理超时阈值。
2. **短文本 TTS 约 5 秒延迟 / 长文本 TTS 耗时较高**：
   - 本次真实 RTX 5090 实测：146 字（2 段）约 54.9s，121 字（2 段）约 47.7s，202 字（3 段）约 71.1s；已知 724 字可达 ~265s。
3. **尚无真正逐段渐进式流式 TTS（Progressive Streaming TTS）**：当前需等全部分段合成完毕后一次性返回 `segments[]` 再按段顺序播放。
4. **本地 9B 模型算术精度限制**：`Qwen3.5-9B` 在复杂数值计算上存在小模型固有局限。
5. **Embedding 模型冷加载约 10 秒**：当前候选环境 `embedding: not_configured`。
6. **长期记忆（Graph Memory / Long-term Memory）**：当前候选环境 `graph_memory: not_configured`，暂未启用。
7. **RAG / 外部知识库检索**：当前未接入外部网络检索（`SearchConsole` 仅为离线模拟/安全投影）。
8. **QQ / NapCat 通道**：候选环境已强制关闭 `QQ_OUTBOUND_ENABLED=false`、`QQ_ALLOW_EXTERNAL_ANALYSIS=false`、`QQ_CHAT_MODE=LOCAL_ONLY`，本次未接入真实 QQ。
9. **ASR / VAD / Live2D / VRM / 游戏联动**：均不在 R13-06 候选验证范围内，保留至后续阶段。
10. **外部付费大模型**：`WEB_ALLOW_EXTERNAL_ANALYSIS=false`、`external_llm: not_configured`，候选环境严格保持纯本地零外呼。
