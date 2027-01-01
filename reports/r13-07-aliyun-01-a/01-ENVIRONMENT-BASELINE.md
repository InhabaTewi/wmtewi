# 01 · 环境基线

## 裁定

**PARTIAL；仅为隔离候选，不是生产验收。** R13-06 保持运行且未改动。R13-07 Core、PostgreSQL 和 Web 预览使用独立端口、网络及数据库。

| 项目 | 实际状态 |
| --- | --- |
| 代码分支 / 部署 SHA | `integration/wmtewi-r13-07-aliyun` / `ead207a209aabd669f56beb7266f4f035906e086` |
| Core / Web | `127.0.0.1:25226` / `127.0.0.1:25227/tewi/` |
| 数据库 | PostgreSQL 17.12、pgvector 1.0.0、Alembic `20270102_0042` |
| Core 存活 / 就绪 | `/health/live` = 200；`/health/ready` = 503 |
| 安全开关 | GTE、后台任务、外部分析及 QQ 外发均关闭；开发认证关闭 |
| 外部服务 | 未连接 Windows GTE、GPU Worker、Qwen 或 TTS |

浏览器验收数据已清理。候选管理员保留；合成 viewer 账户禁用以保留审计记录。记忆、会话和知识库验收数据已清理。

Core 绑定宿主机回环地址。SELinux 当前为 Disabled（本任务未更改）；容器出站网络限制未验证。Core 的容器重启策略为 `no`，主机重启后的自动恢复未配置或验证。

本报告不包含受限运行目录、密钥文件路径或凭据。详细端点与路径仅在受保护的本地 Windows handoff 中。
