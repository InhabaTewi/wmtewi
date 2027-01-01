# 部署与回滚

## 候选边界

- 目标仅为 R13-07 候选 Core；宿主端口 `127.0.0.1:25226`，隔离候选网络。
- 候选 Web 仅监听 `127.0.0.1:25227`，路径 `/tewi/`。
- Core 以 UID/GID `1000:1000` 运行；容器非特权。
- R13-06 Core 与数据库仍在运行；未修改。

## 部署顺序

1. 使用受限候选控制脚本执行状态检查、备份、校验、build/canary 与版本 promotion。
2. 先部署 `disabled`，确认健康。
3. 部署 `gte`，验证同步 GTE provider，后台任务仍关闭。
4. 最后部署 `enabled`；当前 `PERSONAL_GTE_ENABLED=true`、`PERSONAL_BACKGROUND_WORK_ENABLED=true`，`LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=30`。
5. 在 Core promotion 前创建并验证了 R13-07-B 专属数据库/镜像/容器/Web/Nginx 快照；Web promotion 前又创建了独立保护快照。两份备份校验和通过，数据库恢复检查确认 revision `20270102_0042` 与 pgvector `1.0.0`。

## 回滚点

- 原 R13-07 Core 容器以停止状态保留；每次 promotion 也保留前一版本容器。
- 旧 Web 静态目录以版本化目录保留；保护快照内另有 Web/Nginx 文件。
- 回滚控制逻辑要求显式的 R13-07 target 和精确的 preserved-container 名称。
- **本轮没有实际执行 live rollback**，因此只能确认回滚材料和路径存在，不能宣称完整回滚演练通过。

## 未解决

当前 Core restart policy 为 `no`；主机重启后是否自动拉起未配置。网络层出站限制尚未验证。应用级 external LLM 和 QQ 外发仍关闭。
