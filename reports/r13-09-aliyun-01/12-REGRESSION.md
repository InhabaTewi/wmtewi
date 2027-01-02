# 回归结果

| 检查 | 结果 | 说明 |
|---|---|---|
| Python 完整 pytest | PASS | 全套通过，包含项目已有 skip 项 |
| QQ/R12/控制专项 | PASS | 46 tests |
| Web Vitest | PASS | 14 files / 42 tests |
| TypeScript | PASS | `npm run typecheck` |
| Web production build | PASS | `npm run build` |
| Oxlint | PASS with warnings | 未将既有 warning 当作本轮失败 |
| PostgreSQL migration | PASS | 隔离 PostgreSQL/pgvector 17，head `20270104_0044` |
| SQLite migration fixture | PASS | 从兼容的 0042 基线升级；旧版 bootstrap 使用 `CREATE EXTENSION vector` |
| Playwright | NOT_RUN | 现存测试是 R13-06 真实联调，会控制其他环境及 Worker |
| NapCat / QQ 真实登录/消息 | NOT_RUN | 明确禁止本轮执行 |

NapCat 官方镜像拉取尝试因注册表连接超时停止；未绕过 TLS 或使用不可信镜像。
