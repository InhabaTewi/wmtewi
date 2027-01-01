# 08 · 回归与真实验证范围

| 检查 | 结果 | 使用环境 |
| --- | --- | --- |
| 后端全量 `pytest` | 412 通过、2 条仅 Linux 的 socket 用例在 Windows 跳过、7 条已有弃用警告 | 自动化，包含替身、SQLite 与契约测试，不算真实模型验收 |
| Web `npm run build` | TypeScript 和 Vite 构建通过 | 生产构建 |
| Web `npm test` | 12 文件、38 用例通过 | Vitest |
| Web 实际操作 | A 登录、建私有库、上传与重索引、搜索；B 不可见 A 的任务和知识库 | 隔离正式 Core、真实 GTE、PostgreSQL、浏览器 |
| 数据库迁移 | `0042` 升级 → `0041` 降级 → `0042` 再升级 | 独立 PostgreSQL 16 / pgvector |
| 重启恢复 | 新 PID 的 Core 完成上一进程留下的索引任务；尝试 2 次，仅一个活动文档 | 真实 Core 和 GTE |
| Windows 一键入口 | PowerShell 解析通过；两轮仅 GTE、另两轮 GTE 与反向 SSH 联合就绪/状态/停止 | `-NoBrowser -EmbeddingOnly`；联合测试包含容器实向量，不是整机启停 |
| 反向 SSH 自动重连 | 10.076 秒恢复容器端鉴权实向量；未手动清理；活动监听未被覆盖 | 隔离 Linux 宿主和真实 Windows GTE；另用 WSL 实测跳过的 Linux socket 行为 |
| 正式三模型路径 | 未测 | 没有获得 GPU 独占窗口，未替换在线 Worker |

后端全量执行范围包括记忆、上下文、RAG、权限、Embedding、租约重试、Worker/Pools、已有聊天和 TTS 契约。超时恢复、并发遗忘/修改、关闭策略、跨用户访问和任务领取优先级有自动化回归。未用这些测试替代真实 TTS 或 GPU 联合运行。
