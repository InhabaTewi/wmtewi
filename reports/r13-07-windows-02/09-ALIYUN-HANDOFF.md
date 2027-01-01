# 09 · 阿里云隔离部署交接

交付分支：`feature/wmtewi-r13-07-runtime-integration`，基础 `0bfcadd07aa7280203c374c3036db5bd84ebf59f`，包含隧道恢复和检索优先级的可构建代码提交 `9a3d369332267b1e78fe6fa24ab240c7c4ac514c`。构建和验收前请核对交付消息中的 `git ls-remote` 完整 SHA；分支还包含验收记录提交。

1. 隔离备份后执行 Core Alembic 新迁移 `20270102_0042`（上游 `20270101_0041`）。保留原 pgvector、GTE 维护准入和 Worker 身份；生产数据库本轮未改动。
2. Windows 一键工具读取私有 `r13-07-embedding.json`；配置 `remote_socket` 后，CPU GTE 真实预热就绪后自动启动反向 SSH 管理器。同样可独立使用转发脚本的 `--remote-socket` / `--local-port`。使用既有授权身份、BatchMode、严格主机身份验证，不开公网、无需 GatewayPorts。运行期需保留 Core 拉式 Worker、GTE 和受控 SSH 反向转发。
3. 云上预置由 SSH 登录 UID 持有的专用 `0700` 目录与 Python 3、procfs，将**目录**只读挂到 Core 容器，不要只挂 socket inode 或填宿主机 `127.0.0.1`。为 Core 验证与该目录所有者兼容的 UID 映射（隔离探针使用 `--userns=keep-id`），保持未授权容器不可访问。重连前只清理同 UID 所有、已拒绝连接、且检查期间 inode 未变的 Unix socket；保留活动监听和其他文件类型。
4. Core：`EMBEDDING_UNIX_SOCKET=/run/wmtewi-embedding/gte.sock` 为示例容器路径；取消 `EMBEDDING_BASE_URL`（互斥）。配置 `EMBEDDING_MODEL=Alibaba-NLP/gte-Qwen2-1.5B-instruct`、`EMBEDDING_DIMENSION=1536`、`EMBEDDING_API_KEY` 私有运行时 Secret；开启 `PERSONAL_GTE_ENABLED`。真实返回模型、维度和批顺序应匹配。`PERSONAL_GTE_CHAT_TIMEOUT_SECONDS` 默认 2。
5. 先部署支持新结构化任务的 **Windows Worker**，使用新工作区内的一键入口（Worker 从该脚本所属工作区加载），再开启 Core `PERSONAL_BACKGROUND_WORK_ENABLED`，用已绑定的 `WEB_POOL_WORKER_ID`。禁止用旧凭据反复注册。重新构建 Web 并按现有站点的 base 路径部署 bundle。生产上线前停旧候选须确认没有任务并保留可恢复的运行环境。正向 Core 健康与反向进程监督状态均不替代容器内探针。
6. 验收：容器内探测无授权 401、正确模型、两个非零 1536 维单位向量、1 ms 超时；断开隧道可降级聊天，重连之后有向量；验证 A/B、索引状态、Web 操作及 TTS 和正式持续负载。
7. 回滚：先禁新任务及后台能力开关，排空或显式取消失败/挂起任务；不能先删数据库任务。关闭新增 socket 配置或切回以前的 GTE 配置，回退成对 Core/Worker/Web。仅在回滚保护通过后降到 `20270101_0041`。

**本轮证据：** Aliyun 授权 SSH 可达；使用缓存 Core 镜像在 `podman --network none` 的隔离容器内实测 HTTPX Unix socket，正确鉴权及双项实向量，1 ms 超时，断开 `ConnectError`、重连 `200`。补验先预置陈旧 socket 并保留已启动的监听，再中断本轮 SSH 子进程，受控重连无需人工清理，**10.076 秒**后隔离容器再次收到两组真实 1536 维单位向量。没有部署生产 Core，也未验证既有生产容器的 UID/MAC 策略。
