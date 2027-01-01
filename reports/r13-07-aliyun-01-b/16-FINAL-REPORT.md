# 最终报告与 30 问

## 最终裁定

**PARTIAL。** 已部署当前 Core/Web 候选，启用 GTE 与持久化后台 gate，完成 GTE provider 探针、备份校验、聚焦回归和 logged-out Chromium smoke。未完成认证业务链路、真实 Worker 推理/TTS、记忆/RAG 结果验证及 900 秒联合负载；不能裁定 READY_FOR_PERSONAL_DAILY_TRIAL。

## 30 问答

| # | 问题 | 答案 |
|---:|---|---|
| 1 | 当前实际运行 Core 完整 SHA？ | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` |
| 2 | 当前 Web 实际运行版本？ | build-info 为 `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` |
| 3 | 是否继承 Windows-03 修复？ | Core 基于集成 SHA `c99a0e7…`，包含其代码祖先；真实跨端行为仍未完成验证。 |
| 4 | R13-06 是否保留？ | 是；当前仍运行，未修改。 |
| 5 | 是否有可重复候选部署机制？ | 是；候选脚本有状态、备份校验、build/canary、分阶段 promotion 与显式 rollback。 |
| 6 | 是否验证安全回滚？ | 备份/恢复检查和旧 Core 保留已验证；live rollback 本轮未执行。 |
| 7 | 数据库 revision？ | `20270102_0042`；pgvector `1.0.0`。 |
| 8 | 手工记忆补丁正式部署？ | 代码在当前 Core commit 中；实际用户效果未验证。 |
| 9 | M02/M03/M05 是否真实通过？ | 否；历史 Windows-03 有 FAIL，本轮受认证前提阻塞。 |
| 10 | 语义检索是否实际开启？ | `PERSONAL_GTE_ENABLED=true`；业务记忆/知识语义检索尚未验证。 |
| 11 | 持久化后台任务是否开启？ | gate 为 true；未验证真实 enqueue/claim/retry/completion。 |
| 12 | 正式业务是否调用 Windows GTE？ | 候选 Core GTE provider 的合成探针通过；普通用户业务请求未执行。 |
| 13 | 是否真实写入 PostgreSQL 1536 维向量？ | 无本轮业务写入证据；不能回答已通过。 |
| 14 | 上传 503 根因？ | `PERSONAL_GTE_ENABLED=false` 时 `personal_gte_available()` 拒绝 private embedding；当前 gate 已开，但上传恢复未通过认证验证。 |
| 15 | 五种文档是否全部可上传？ | 历史 parser 独测覆盖五种格式；本轮实际用户上传/索引未验证。 |
| 16 | 长期记忆 20 项通过多少？ | 本轮 0 PASS / 20 BLOCKED；M02/M03/M05 历史 FAIL 保留。 |
| 17 | 知识库 25 项通过多少？ | 本轮 0 PASS / 25 BLOCKED；Windows-03 历史为 1 PASS / 23 BLOCKED / 1 PARTIAL。 |
| 18 | A/B 已索引内容隔离？ | 未验证；本轮未创建普通用户或索引内容。 |
| 19 | 自动记忆提取工作？ | 未验证；没有真实聊天。 |
| 20 | Web 审核、修改、遗忘记忆？ | 本轮仅 logged-out smoke，认证交互未验证。 |
| 21 | Web 上传/管理知识库？ | 未验证。 |
| 22 | 回答展示真实来源？ | 未验证；没有真实 RAG 答案。 |
| 23 | GTE 故障降级？ | 未做受控中断与恢复验收。 |
| 24 | 5 秒 Worker 领取问题？ | 最终候选配置有界调整为 30 秒；真实 Worker 负载下仍未验证。 |
| 25 | 5530 字符 HTTP 409 原因？ | 未复现；代码将 `LookupError` 映射为 409，可能涉及 session ownership；输入上限 8000，不能断言是长度问题。 |
| 26 | 900 秒跨端负载？ | 未执行。 |
| 27 | 非预期 500/503 或任务丢失？ | 本轮健康与代理探针未见非预期 500/503；队列为空，无法评估任务丢失。 |
| 28 | Windows 是否必须更新 candidate.json？ | 若 SHA pin 仍是旧值则必须更新；本轮未读取或修改私有配置。 |
| 29 | GitHub / Git bundle 状态？ | GitHub 未尝试；最终离线 bundle、二进制 patch 与 SHA256SUMS 将在最终文档提交后生成并验证。 |
| 30 | 是否具备长期记忆/知识库日常试用条件？ | 否；最终裁定 PARTIAL，等待授权业务验收。 |

## 最终交付边界

不得将 readiness、provider 探针、parser 单测或 UI 登录页 smoke 解释成真实 Qwen、TTS、长期记忆、RAG 或跨端稳定性通过。上述未验证项需要受批准凭据及 Windows 联合操作后重测。
