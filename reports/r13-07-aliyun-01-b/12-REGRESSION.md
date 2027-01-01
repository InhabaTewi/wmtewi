# 自动化回归

| 范围 | 结果 | 注释 |
|---|---|---|
| 后端 readiness / memory / knowledge / background-work 聚焦测试 | 32 passed | SQLite 3.55 动态库；含 Unix-socket readiness 回归 |
| Web Vitest | 13 files / 40 tests passed | 当前候选源码 |
| Web TypeScript | passed | `npm run build` 内含 `tsc -b` |
| Web 生产构建 | passed | app base `/tewi/`，build-info 为当前 SHA |
| Chromium logged-out smoke | passed | 登录页、dev-auth 隐藏、移动端无横向溢出、无 pageerror |
| 完整 authenticated Playwright | BLOCKED | 缺保护管理员密码与 fixture |
| 真实业务 PostgreSQL/pgvector 写入 | BLOCKED | 没有认证用户业务数据 |
| 完整后端全套件 | 本轮未运行 | 不将聚焦结果外推为全套件通过 |

SQLite 3.26 不支持本项目测试使用的 `UPDATE … RETURNING`；本轮使用已验证的 SQLite 3.55 运行聚焦测试。历史 Windows-only 跳过与 Windows-03 结果分开保留，不把 SKIP 统计混入本轮 32 项。
