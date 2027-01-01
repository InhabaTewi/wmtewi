# 11 · 未完成项与风险

| 状态 | 项目 | 影响 / 下一步 |
| --- | --- | --- |
| BLOCKED | Windows SSH 公钥登录 | `wmops` UID 1000 是 socket 操作账户；Windows 实际登录和主机指纹未验证 |
| BLOCKED | GTE 服务与真实 UDS | 当前无 socket 文件；需 Windows 启动 GTE/反向 tunnel 后验证鉴权、模型、1536 维与恢复 |
| BLOCKED | Worker 注册/心跳 | 无 Worker 已注册；需首次 bootstrap 后确认 `r13-07-web-01` ONLINE |
| NOT_RUN | Qwen/TTS、真实聊天、真实文档索引/RAG | 本轮没有真实模型连接 |
| NOT_RUN | 整机/公网出站限制 | bridge 网络出站隔离未验证；应用级外部调用已关闭 |
| RISK | Core restart policy 为 `no` | 主机重启后的自动拉起未配置/验证 |
| RISK | SELinux Disabled | 属主机既有状态；本轮未变更 |
| LIMITATION | 当前 R13-06 PowerShell 控制器 | 固定 R13-06 转发端口；不能用 `-LocalCore` 连接云端候选。交接提供当前 CLI 的手动路径 |

`/health/ready` 503 是当前依赖未连接的准确状态，不是存活失败。记忆 UI 的人工录入/维护与账户隔离通过；没有向量的语义记忆召回和 RAG 不可宣称通过。

本轮最终自动化：后端 411 PASS / 11 SKIP，Web 40 PASS，浏览器 1 PASS；最终重跑无 FAIL。第一次使用 SQLite 3.26 的 pytest 失败已由兼容 SQLite 3.55 的全量重跑解决，过程记录在回归报告。
