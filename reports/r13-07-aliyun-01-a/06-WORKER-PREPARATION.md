# 06 · Worker 准备

| 验收项 | 结果 |
| --- | --- |
| 目标 Worker ID | `r13-07-web-01` |
| Core `WEB_POOL_WORKER_ID` | `r13-07-web-01` |
| bootstrap token | 已在 SSH 操作账户的私有 0700 目录中暂存，文件 mode 0600 |
| 已注册 Worker | 无 |
| 在线心跳 / 能力 | NOT_RUN；不得伪造为 ONLINE |
| 后台任务开关 | `PERSONAL_BACKGROUND_WORK_ENABLED=false` |

首次启动使用当前源码 `scripts.gpu_chat_worker` 的 `--bootstrap <受保护文件路径>`。注册成功后，Worker 会获得并保存按 Core URL 与 Worker ID 绑定的正式 token；之后启动不得重复使用 bootstrap token。确认正式 token 已落盘后，删除 Windows 上的一次性副本及云端暂存副本。

现有 [R13-06 Worker 控制脚本](../../scripts/r13_06_worker_ctl.ps1) 固定映射 R13-06 Core/Web 端口和 Worker 默认 ID。`-LocalCore` 仅针对隔离回环 Core，并拒绝管理远端 Embedding tunnel。**不得用它连接本云端候选。** 本地 handoff 提供手动 SSH 正向转发及当前 CLI 启动/排空模板。

Windows SSH 认证、Worker 在线注册、GPU 能力、真实 Qwen/TTS 任务均未验证。
