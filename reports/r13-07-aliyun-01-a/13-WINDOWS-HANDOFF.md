# 13 · Windows 联调交接

## 当前可用参数

- 候选部署 SHA：`ead207a209aabd669f56beb7266f4f035906e086`
- 候选 Core/Web 宿主机端口：25226 / 25227。
- 建议 Windows loopback 转发：25326 / 25327；浏览器入口 `http://127.0.0.1:25327/tewi/`。
- Worker ID 与 `WEB_POOL_WORKER_ID`：`r13-07-web-01`。
- SSH 目标别名：`AliyunServer2`；目标身份须映射云端 `wmops` UID/GID 1000。Windows 实际 SSH 认证仍待验证。

## 重要控制器限制

当前 [Worker 控制脚本](../../scripts/r13_06_worker_ctl.ps1) 默认转发到 R13-06 的 25216/25217，并默认使用 R13-06 Worker ID。`-LocalCore` 仅用于隔离的 loopback Core，不能管理远端 GTE tunnel。不得把它用于云端候选。当前源码 CLI `scripts.gpu_chat_worker` 可通过 loopback SSH 转发接入，具体模板仅在受保护的本地 handoff 中。

本地受限交接文件包含 socket 路径、一次性 bootstrap 文件位置、GTE 私有配置字段和可复制的 PowerShell 正向转发、Worker 启动/排空与 Secret 交接模板。该文件不得提交 GitHub；本报告不复述其敏感路径。

第一次启动后须验证真实 Core 心跳和 Worker 能力；连接 GTE 后须先验证真实 Bearer、模型、维度及 Core 容器访问，再按变更流程启用 GTE。后台工作仅在 Worker 已在线并通过实际任务探针后启用。
