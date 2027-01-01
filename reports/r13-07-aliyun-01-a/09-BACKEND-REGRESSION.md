# 09 · 后端与前端回归

| 检查 | 结果 |
| --- | --- |
| Linux 后端完整 pytest | 411 PASS / 0 FAIL / 11 SKIP |
| Vitest | 40 PASS / 0 FAIL，13 个测试文件 |
| TypeScript | `npm run typecheck` PASS |
| Oxlint | 退出码 0；有既存警告，未因本任务扩展修复 |
| Web 生产构建 | `npm run build` PASS |
| Chromium | 1 个候选 E2E 用例 PASS |

11 个 Skip 均由平台限定条件触发：Windows 权重路径、PowerShell/Windows 监听与进程组、Windows ACL/token-store 或 win32 desktop API。它们没有被计为 PASS。

首次在项目 venv 直接运行 pytest 时，宿主 Python 的 SQLite 3.26.0 不支持测试所用的 `UPDATE … RETURNING`，造成 7 项 SQLite 用例失败。未修改应用代码；随后使用 SQLite 3.55.0 动态库重跑完整套件，得到上表结果。此为环境兼容验证说明，不隐去首次失败。

这些自动化覆盖合成 provider、SQLite/测试数据库、权限、记忆策略、任务租约/重试及隔离合同；不能替代真实 GTE、Windows Worker、GPU 模型或持续业务验收。
