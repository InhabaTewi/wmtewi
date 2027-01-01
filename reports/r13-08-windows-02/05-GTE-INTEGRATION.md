# Windows GTE 反向通信

真实 `Alibaba-NLP/gte-Qwen2-1.5B-instruct` 在 CPU 四线程运行。使用新的 Windows 私有 ACL、独立合成 Bearer 和严格校验 SSH 反向 Unix socket；只读挂载到同一候选 Core 镜像启动的无网络隔离验证容器，未复用 R13-07 凭据。

无凭据/错误凭据/正确凭据：401/401/200。3 个中文输入验证模型 ID、1536 维、有限并归一化、顺序一致、同题相似度高于无关题。两个容器探针总耗时为 464 ms 和 456 ms，非 P95；首次控制启动至模型就绪 12999 ms（含预热）。有序停止后原路由不可达，独立重启后恢复。首次因目录继承 ACL 被正确拒绝，改用独立、安全的显式 ACL 后重试通过。

**实际候选 Core 未挂载 socket，未配置 `PERSONAL_GTE_ENABLED`/后台任务。** 该证据不是候选模型索引、写入 pgvector 或 RAG 端到端通过。临时 GTE 和凭据已清理，旧 GTE 不变。
