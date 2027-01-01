# R13-07 Aliyun 01-B 执行摘要

**裁定：PARTIAL，不具备 READY_FOR_PERSONAL_DAILY_TRIAL 条件。**

本轮只升级隔离的 R13-07 候选，没有切换生产、重启 Windows Worker/GTE，也未修改 R13-06。

## 当前状态

| 项目 | 实际结果 |
|---|---|
| Core | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`，候选容器健康 |
| Web | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188`，build-info 与 Core 对齐 |
| 数据库 | Alembic `20270102_0042`，pgvector `1.0.0` |
| GTE | 开关已启用；真实 Core provider 生成有限、1536 维、单位归一化向量 |
| 后台任务 | 开关已启用，领取等待上限 30 秒；当前队列没有任务 |
| 健康状态 | database/persona/local_llm/embedding/worker_pool/tts 为 `ok`；external_llm/graph_memory 未配置 |
| 回归 | 聚焦后端 32 项通过；Web 13 个文件、40 项通过；TypeScript/生产构建通过 |
| 浏览器 | 登录页 Chromium smoke 通过；完整认证验收受保护凭据与 fixture 缺失阻塞 |
| 长期记忆、真实知识索引/RAG、Worker 推理/TTS、900 秒联合负载 | 未验证 |

## 阻塞与风险

当前 shell 未提供候选管理员密码文件和合成文档 fixture，专用合成 Core 服务端口也未监听。未猜密码、未启用 dev-auth、未改数据库伪造用户数据。后台开关虽已打开，但没有真实任务被排入/领取/重试；健康状态不等于业务链路通过。

候选 Core 的重启策略仍为 `no`，主机重启后的自动恢复未验证；网络层出站限制未验证。完整长期记忆和 RAG 接受测试、真实 Qwen/TTS 推理及跨端 900 秒工作负载均须待授权登录和 Windows 联合窗口。

## 交付

本目录包含 16 份脱敏报告和验收工作簿。受保护的本地 Windows handoff 与离线 Git bundle/patch 另行保存，不含秘密值。GitHub 推送未尝试；离线交付状态见最终报告。
