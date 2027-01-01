# Windows-03 · 14-ALIYUN-HANDOFF

- 发布代码 `d9de8f8730263044f4a2ac86a2dd09b593a16992`；Windows Worker 运行文件版本 `4f2a8b7260ba731736ac023ace35a8d2397eefb2`，当前部署 Core/Web `ead207a209aabd669f56beb7266f4f035906e086`。升级候选 Core 时必须包含手工记忆补丁 `8fed02923fe8b75d53d56b9fc414c8d313b8f821`。该补丁无需新迁移；0042 已在候选库，确认 `vector` 扩展。
- 保留管理者私有文件中的实际 Core/Web 端口、候选 socket 和凭据，勿复制到报告。只读容器挂载且有效 UID 可读；保留现有 Worker token。Windows 保持 GTE、Worker、双向 SSH。
- 使用正式候选部署机制备份镜像配置、核对目标、排空。保持 `PERSONAL_GTE_CHAT_TIMEOUT_SECONDS=2`；在明确验证回滚的前提下候选专用启用 `PERSONAL_GTE_ENABLED`、`PERSONAL_BACKGROUND_WORK_ENABLED`。禁止用未经验证的容器重建命令或修改生产。
- 候选 Nginx proxy_read_timeout 180s 已验证并重载。后续部署保存这项配置。仅切换环境开关本身不要求重建 Web；Windows 私有 `candidate.json` 可分别固定 `core_sha` 和 `web_sha`（省略后者则两者一致）。更新 Web 时应保留 `/tewi/` 及 build-info SHA。
- 回滚：先禁新写并排空、用候选控制器停 Worker 与自有双向 SSH、保留候选数据库，按已验证的 Windows R1 独立控制路径恢复。回滚 Nginx 时用本机受保护备份，只重载经 PID 验证的候选主进程。Worker 文件 ACL 仅候选 UID，若回滚移除该新增命名 ACL；勿泄露或轮换凭据。迁移不可在新写入后贸然降级。
- 重新验收正式浏览器/容器路径的完整 M01–M20、K01–K25 与持续负载；不以单一健康探针代替。
