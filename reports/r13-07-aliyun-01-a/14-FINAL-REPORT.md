# 14 · 最终报告

## 最终裁定：PARTIAL

完成隔离候选 Core/Web 部署、0041/0042 数据库迁移及备份恢复验证、无模型依赖的浏览器验收、回归和受限 Windows handoff。R13-06 未改动，不切生产。

### 25 问逐项回答

1. **实际部署完整 SHA？** `ead207a209aabd669f56beb7266f4f035906e086`；Core 与 Web build-info 一致。
2. **包含 Windows R1？** 是；`b43f84f23f35c45c576ee21ed41781410b037558` 为部署祖先。
3. **继承 R13-06 云端修复？** 是；`42046fb1f4d8629ad2748428a3c9dd524238b794` 与 `6af8a0067b924b8f047af1a22db8ea13bb542ff2` 均为祖先。
4. **R13-06 是否保留？** 是，本轮未改动。
5. **PostgreSQL/pgvector 版本？** PostgreSQL 17.12 / pgvector 1.0.0。
6. **当前 Alembic？** `20270102_0042`。
7. **0041 和 0042 是否迁移成功？** 是，隔离数据库升级通过；降级保护也已验证。
8. **备份可恢复？** 是，独立恢复验证通过，临时容器及网络已清理。
9. **Core 名称/端口？** `inaba-core-r13-07`，宿主机仅 `127.0.0.1:25226`。
10. **Web 地址？** 宿主机 `http://127.0.0.1:25227/tewi/`；Windows 建议经 25327 转发。
11. **Web 登录？** 是，候选管理员密码登录通过 Chromium。
12. **记忆功能？** 手动创建、更正、冲突确认、拒绝、遗忘、策略调整和持久化 UI 可用；真实语义召回未测。
13. **知识库功能？** 私人集合、五类文件上传入口和检索 UI 可用；因无 GTE，真实索引/向量检索未通过。
14. **A/B 隔离？** 通过合成 viewer/admin 浏览器验收；越权读取会话、记忆、集合被拒绝。
15. **后台任务默认安全关闭？** 是；接口返回 `503 Personal work is not enabled`，不代表队列为空。
16. **GTE socket 目录准备？** 是；私有目录及只读容器挂载权限已验证，实际 UDS 文件/服务尚未连接。
17. **Core 访问权限正确？** 目录层已验证可读/遍历、不可写；真实 socket connect 尚未验证。
18. **Worker ID？** `r13-07-web-01`，同时配置在 `WEB_POOL_WORKER_ID`；当前无 Worker 注册。
19. **Windows 首次如何接入？** 使用独立 25326/25327 正向隧道，再以当前 `scripts.gpu_chat_worker` CLI 和一次性受保护 bootstrap 文件注册；不得用 `-LocalCore`。
20. **GTE Secret 如何交接？** 使用受保护本地 `embedding.key`，经已验证 SSH 身份传至受限 staging，由云端创建 Podman Secret 并仅在候选 Core 重新部署时注入；不得放进命令文本、Git 或普通日志。
21. **浏览器通过多少？** 1 个 Playwright E2E 用例通过，内含多项断言；不报告为 35 个独立测试。
22. **后端/前端结果？** Linux pytest 411 PASS / 0 FAIL / 11 SKIP；Vitest 40 PASS；typecheck/build PASS；lint 退出码 0（保留既存警告）。
23. **仍有哪些 FAIL/BLOCKED/NOT_RUN？** 最终回归无 FAIL。SSH 登录、GTE、真实 UDS、Worker ONLINE、Qwen/TTS、真实索引/RAG 为 BLOCKED 或 NOT_RUN；SELinux Disabled、出站隔离未验证及 Core 无重启策略为风险。
24. **GitHub/bundle 状态？** 非交互 HTTPS 推送因无可用 Username 凭据未完成；没有更改凭据。最终提交通过独立 bundle、patch、SHA256SUMS 离线交付，校验和及 `git bundle verify` 通过。未 force-push、未合并 main。
25. **具备 Windows 实际联调条件？** 有明确端口、Worker ID、CLI 与受保护凭据交接路径；但 Windows SSH 身份和 GTE/Worker 尚未实际连通，故裁定 **PARTIAL**，不是 READY 或生产通过。

本次不宣称真实云端 GTE、RAG、长期记忆全链路、真实 GPU Worker 或生产验收通过。
