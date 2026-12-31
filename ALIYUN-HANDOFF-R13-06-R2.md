# 阿里云下一阶段交接文档：ALIYUN-HANDOFF-R13-06-R2

> 面向 `R13-06-ALIYUN-03` 候选环境同步部署与双端最终验证。本文档已脱敏，不含任何真实密码、Token、SSH 私钥、服务器公网 IP 或私人数据。

---

## 1. 当前集成分支

`integration/wmtewi-r13-06-windows-gpu`

## 2. 完整 Git SHA

- **上一轮云端候选已部署基线**：`74df9419e6c946e2cffd3bb4d50b0534b3ccc903`（`R13-06: worker enabled toggle + GPU telemetry + web admin console`）
- **核心代码与验收证据提交**：`9edae9ca2f88c056808304c1b9187f22b6d74b06`（含 `apps/control_api/main.py`、`apps/web/src/ChatRuntime.tsx`、Windows Worker 修复、测试与原始验收 JSON）
- **一键启动脚本幂等加固提交**：`e9798a7`（`scripts/r13_06_worker_ctl.ps1`）
- **本轮 16 工作表 Excel 终版提交**：`6022c0203473027501afea81aad0dc32e1eb2d37`（`WMTEWI-R13-06-WINDOWS-02-RESULT.xlsx` + `_build_excel.py`）
- **文档与交接提交**：本文件所在的最新分支提交（以 `origin/integration/wmtewi-r13-06-windows-gpu` 远端最新 SHA 为准，部署时 `git pull --ff-only` 即可覆盖以上全部提交）。

## 3. 相对现有云端候选版本（`74df941`）的差异

相对阿里云候选容器当前运行的 `74df941`，本分支共包含三类差异：

1. **云端业务代码差异（2 个文件，共 +21 / -1 行）**：
   - `apps/control_api/main.py`：`list_user_session_messages()` 查询排序由 `order_by(Message.created_at)` 改为 `order_by(Message.created_at, case((Message.role == "user", 0), else_=1), Message.id)`，消除同事务同毫秒下 `user` 与 `assistant` 消息乱序的风险。
   - `apps/web/src/ChatRuntime.tsx`：`SpeechPlayer` 新增 `stopPlayback()` 与「停止语音」按钮（`<button type="button" onClick={stopPlayback}>停止语音</button>`），点击后立即暂停并将 `currentTime` 归零。
2. **仅 Windows 本地 GPU 节点代码与配置差异**：
   - `apps/local_model_worker/r12c_model_service.py`（增加 `--cache-ram 0`、`force_stop()` 及超时强杀）、`apps/local_model_worker/gpu_pool.py`（退出槽位自动回收到 `SUSPENDED` 重载 + 真实模型显示名上报）、`apps/local_model_worker/pool_worker.py`、`configs/gpu-pool-5090.json`（端口 `25122`、真实模型名与音色名）。
   - `scripts/r13_06_worker_ctl.ps1`、`启动未梦.cmd`、`查看未梦状态.cmd`、`停止未梦.cmd`（一键启停、`-NoBrowser` 静默参数、重复启动幂等）。
3. **测试与脱敏交付材料差异**：
   - `tests/test_r12c_model_service.py`、`tests/test_gpu_pool.py`、`tests/test_pool_worker_recovery.py`、`apps/web/e2e/r13-06-windows-30.spec.ts`、`apps/web/e2e/r13-06-windows-audio.spec.ts`。
   - `scripts/r13_06_embedding_realrun.py`、`scripts/r13_06_mixed_load.py`、`R13-06-WINDOWS-02/` 与 `reports/r13-06-windows-02/`。

## 4. 哪些修改仅 Windows 需要

以下变更仅影响本地 RTX 5090 Worker 与验收环境，**无需**部署到阿里云：
- `apps/local_model_worker/`（`r12c_model_service.py`、`gpu_pool.py`、`pool_worker.py`）
- `configs/gpu-pool-5090.json`
- `scripts/r13_06_worker_ctl.ps1`、`scripts/r13_06_embedding_realrun.py`、`scripts/r13_06_mixed_load.py`
- `启动未梦.cmd`、`查看未梦状态.cmd`、`停止未梦.cmd`
- `tests/`、`apps/web/e2e/`、`R13-06-WINDOWS-02/`、`reports/`

## 5. 哪些修改必须/建议部署到云端

以下 2 处变更影响云端候选服务行为，**建议在 `R13-06-ALIYUN-03` 同步部署**：
1. `apps/control_api/main.py`（Core 容器）：保证多轮聊天与刷新恢复时会话消息严格按“同轮 user 在前、assistant 在后、按 id 稳定排序”。
2. `apps/web/src/ChatRuntime.tsx`（Web 前端静态包）：向浏览器暴露显式「停止语音」按钮，使音频交互与本地验收代码一致。

> 注：两项修复均属向前兼容的小范围缺陷修复，不影响已有 API 路由、鉴权、生产环境或旧 T09 服务。

## 6. 哪些修改涉及数据库

**无数据库 Schema 变更，无需执行任何数据库迁移（Alembic/SQL）**。
- `apps/control_api/main.py` 仅调整现有 `SELECT` 查询的 `ORDER BY` 子句，使用既有字段 `created_at`、`role`、`id`。
- 不修改现有用户表、会话表、Worker 表或人格数据（不触碰 V5）。

## 7. 哪些修改涉及前端重新构建

**需要重新构建候选 Web 前端**：
- 变更文件：`apps/web/src/ChatRuntime.tsx`
- 构建命令（在 `apps/web` 目录）：`npm run build`（即 `tsc -b && vite build`，本地已验证 42 模块构建通过，`vitest` 37/37 通过）。
- 将新生成的 `apps/web/dist/` 同步至候选 Web 容器（仅限候选环境，禁止覆盖正式生产或旧 T09）。

## 8. 哪些修改涉及 Core 重新构建

**需要重新构建候选 Core 容器镜像并重启**：
- 变更文件：`apps/control_api/main.py`
- 影响范围：仅候选 Core 容器（监听候选本地转发端口，对应 Windows 侧 `25316`）。
- 依赖无新增（`pyproject.toml` / `requirements` 未变化）。

## 9. 哪些接口或协议发生变化

**无破坏性接口或协议变更**：
- Control API 路径、请求/响应 JSON 字段、鉴权方式、Worker 心跳协议与租约协议均保持 100% 兼容。
- `GET /api/chat/sessions/{session_id}/messages` 响应结构不变，仅输出顺序变为确定性排序。
- Worker 心跳继续上报真实 `display_name`（如 `Qwen3.5-9B`、`Qwen3-TTS-12Hz-1.7B-VoiceDesign`），完全兼容现有管理台展示逻辑。

## 10. 是否需要重新注册 Worker

**不需要重新注册 Worker**：
- 候选 Core 重启后保留既有数据库中的 Worker 记录与凭据；Windows 侧本地 Worker Token（位于 `%LOCALAPPDATA%\WMTEWI-R13-GPU`）无需重新 bootstrap。
- 重启 Core 后等待约 5~10 秒（一个心跳周期），Windows Worker 将自动恢复 `effective_status=ONLINE`。

## 11. 部署顺序

仅针对 **候选环境**（严禁触碰正式生产和旧 T09）：

1. **备份当前候选镜像标签与配置快照**（便于秒级回滚）。
2. **拉取最新集成分支**：`git fetch origin integration/wmtewi-r13-06-windows-gpu && git checkout integration/wmtewi-r13-06-windows-gpu && git pull --ff-only`。
3. **重建并重启候选 Core 容器**：基于最新 `apps/control_api/main.py` 构建并滚动重启，立即验证 `/health` 返回 `{"status":"ok"}`。
4. **重建并更新候选 Web 前端**：在 `apps/web` 执行 `npm run build` 并更新候选 Web 静态产物/容器。
5. **在 Windows 侧只读检查双端状态**：执行 `.\scripts\r13_06_worker_ctl.ps1 status` 确认 `CORE_HEALTH=ok`、`effective=ONLINE`、`CAPABILITIES=llm.inference,tts`。
6. **执行部署后冒烟验证**（见第 13 节）。

## 12. 回滚方法

1. 若 Core 或 Web 新版本异常，直接将候选容器切回部署前备份的 `74df941` 镜像标签并重启（因无数据库迁移，支持无损即时回滚）。
2. 如需源码回滚，切回基线提交 `74df9419e6c946e2cffd3bb4d50b0534b3ccc903` 重建候选 Core 与 Web。
3. 回滚后执行 `.\scripts\r13_06_worker_ctl.ps1 status` 确认本地 Worker 仍为 `ONLINE`。

## 13. 部署后需要验证的具体功能

1. **Core 健康与 Worker 在线**：`/health` 返回 `ok`，管理台展示真实 RTX 5090、`ONLINE` 及 `llm.inference,tts`。
2. **会话消息排序稳定性**：连续发送 2~3 轮聊天后刷新页面，确认每轮用户消息均严格排在对应助手回复之前，无同毫秒倒序。
3. **真实对话 + TTS 语音播放 + 「停止语音」按钮**：
   - 在 `LOCAL_ONLY` 模式发起聊天并点击语音播放。
   - 确认页面出现「停止语音」按钮，播放中点击后音频立即停止且 `currentTime` 归零，再次点击播放可正常重新播放。
   - 多段语音（超过 100 字回复）按 `1/N → N/N` 顺序播放完结。
4. **隔离核查**：确认正式生产环境、旧 T09 服务及默认人格（未激活 V5）均未受任何影响。

## 14. 已知风险

1. **超长文本 TTS 首段等待较长（沿用历史 `BLOCKED`）**：当前 Control API `/speech` 按 100 字切分并串行合成完所有段后才整包返回 JSON，超过 1500 字文本可能等待 >7 分钟；该架构限制留待 `R13-10` 流式 TTS 阶段解决，部署后不建议在常规前端验收中输入 1500 字以上超长语音请求。
2. **按需加载空闲期 `loaded_model` 为空**：Worker 刚启动且未加载权重时心跳 `loaded_model` 为空字符串，属按需加载正常表现，待管理台 UI 后续优化显示为“待命（按需加载）”。
3. **本地大模型算术精度固有局限（历史 `FAIL`）**：Qwen3.5-9B 纯文本心算大数乘法（如 `1234 × 5678`）可能产生误差，需留待后续 MCP/计算器工具阶段解决。
4. **Lumine2 视觉模型未启用**：当前处于 `DISABLED`（`VISION_STARTUP_PEAK_NOT_VERIFIED`），不应在云端启用视觉路由。
5. **安全合规红线**：任何情况下禁止将本地凭据、Worker Token、管理员密码、模型权重或未脱敏日志提交至公开 Git 仓库。
