# 07 · Web 部署

| 项目 | 结果 |
| --- | --- |
| 候选入口 | `http://127.0.0.1:25227/tewi/` |
| API 转发 | 候选 Core `127.0.0.1:25226` |
| Web base / API base | `/tewi/` / `/tewi` |
| Build info SHA | `ead207a209aabd669f56beb7266f4f035906e086` |
| 静态入口 | HTTP 200 |
| Nginx 配置验证 | PASS |
| 密码登录 | Chromium 验收 PASS |

本轮修复了大请求缓冲目录权限：Nginx 使用仅 worker 可访问的候选临时目录。修复后大 DOCX 请求能够到达 Core，并按预期因 GTE 未配置返回 503，而非 Nginx 500。

Web 的索引/检索 UI 可操作；由于 GTE 未连接，真实向量索引和 RAG 不可用。`/user/work` 在后台任务关闭时明确返回 503，不表示任务队列为空。
