# 回归证据口径

- SQLite 3.26 原始快照：3 PASS / 7 FAIL；修复后 Linux 11 PASS、Windows 同组 11 PASS。
- 真实隔离数据库专项：5 PASS，含 SQLite 增量、PostgreSQL/pgvector 迁移和三类并发预算。
- Windows 完整后端及隔离 Chromium：836 PASS / 0 FAIL / 7 SKIP。4 个需独立 PostgreSQL 的用例另行通过，3 个为 Linux SSH 文件系统专用。保留历史失败，契约、Mock 和真实模型分层列示。
- Vitest：42 PASS；TypeScript/Vite 生产 `/tewi/` 路径构建成功。既有 Web lint 警告未作为本轮修复范围。
- 真实候选模型流程、20 项来源、30 秒排队及完整授权矩阵的阻塞/未执行见工作簿及交接。
