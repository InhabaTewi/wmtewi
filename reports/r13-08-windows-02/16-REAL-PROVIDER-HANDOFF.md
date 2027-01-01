# 下一阶段交接

1. 保存可回滚的 R13-08 Core 镜像、Web 静态构建和 R13-08 PostgreSQL 0043 备份；核实原容器启动配方、环境边界、网络和可逆部署步骤。部署本分支批准的代码，更新 OCI revision 和 Web `build-info.json`，不要重用 R13-07 配置。
2. 配置独立 `WEB_POOL_WORKER_ID`，单独受限 `INABA_WORKER_SERVICE_TOKEN_FILE`、只读 Ubuntu/Linux 容器 Unix socket 挂载及 `EMBEDDING_UNIX_SOCKET`。同一把独立 Bearer 仅在批准的 Core/Windows 私有材料里部署，启用 `PERSONAL_GTE_ENABLED` 和 `PERSONAL_BACKGROUND_WORK_ENABLED`，保留 2 秒预算。数据库保持 0043，不预先调整生产数据库。
3. 私有 `candidate.json` 固定 Core/Web 完整版本和独立端口。按 [快速开始](17-USER-QUICK-START.md) 验证正向 SSH、反向 socket、真实 Worker 心跳、模型/TTS、任务领取/续租及回传；目标完全就绪、原队列排空且可恢复后才切换 GPU。
4. 继续使用隔离 HTTPS 契约 Provider。先重验七类真实授权、三模式请求数、算术、版本/片段身份、费用、取消及恢复，最后恢复并检查 R13-07。满足全部门槛后才可申请真实供应商测试。
5. 真实供应商须提供经批准的官方 HTTPS URL/区域、协议、模型 ID/别名、输入/输出/缓存价格和价格版本、币种/调用及费用预算、允许的数据范围及付费测试授权。经受保护终端运行 `bash scripts/r13_08_provider_secret.sh SECRET_REF`，按输出的指令在隔离 Core 启动时注入 Secret 引用。禁止在 Web、普通文件、命令行、Git、工单或报告填密钥。
