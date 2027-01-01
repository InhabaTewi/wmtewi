# R13-07 Windows 候选实现

研发分支：`feature/wmtewi-r13-07-memory-rag`，独立 worktree `wmtewi-r13-07-memory-rag`。Windows 基线 `3a771768628dcc05ca0378511732c8825f66642d`，恢复的 R13-07 检查点 `afc3f74813fc64e57906cde2c0c1a595728e7e33`，云端整合提交 `25ab6646c3850d86974b0a8eb1dc13ac99b7cb7b`。

保留了云端修复：消息排序、Worker 心跳与待命展示、正式语音停止及多段归位。没有把历史 `shared` 视为跨会话许可。新增鉴权个人记忆、审阅与版本、真实语义召回、有限会话摘要、文档索引、混合检索及 Web 管理。

这是 Windows 隔离研发候选，不是正式环境部署结论。以[验收矩阵](./WMTEWI-R13-07-WINDOWS-01-RESULT.xlsx)和[最终报告](./15-FINAL-REPORT.md)为准；未执行或阻塞的项目不能算通过。

验收覆盖真实 Qwen、GTE、Chrome 和隔离 PostgreSQL/pgvector。M01–M40 为 39 PASS、1 FAIL；100 道 RAG 标准题的 Recall@5 为 100/100、结构化来源 100/100、答案 96/100。模型回答保真和正式混合负载仍有失败，不能据此申请上线。
