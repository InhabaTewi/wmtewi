# 10 — 历史验收审计（Historical Acceptance Audit）

依据：仓库内数百份历史报告（T08/T09/R12/R13 + P05B 系列）+ repo memory `/memories/repo/wmtewi_analysis.md`（311 行，权威 gap 分析）。

## 一、已验收通过的关键节点

| 任务 | 结论 | 证据 |
|---|---|---|
| T01–T06 云端就绪核心 | ✅ | `main` 755e107 |
| T08-2 云核心 / T08-4 本地推理 / T08-6 本地云回退 / T08-7 生产加固 | ✅ | t08-* 分支 + 报告 |
| M01 云端核心 | ✅ | `m01-cloud-core` 65b1dcd |
| T09-13C pgvector 迁移 + 秘密泄漏审查 | ✅ | T09-13C_* 报告 |
| T09-16B 生产对齐源码门 | ✅ | T09-16B_0_* 报告 |
| T09-16/17/18/19 图谱记忆（Neo4j/Graphiti） | ✅ | 迁移验证报告 |
| R12-A/B 聊天偏好 | ✅ | `feature/wmtewi-r12ab-chat-preference` |
| R12-C 桌面智能体 + gte 检索 | ✅（部分） | `feature/wmtewi-r12c-desktop-agent` +23 |
| R13-03 集成 RC1/RC2（8 能力就绪） | ✅ | `integration/wmtewi-r13-03-rc2` +47 |
| R13-04 人格 V4/V5 | ✅ | persona-v4 +48 / v5 +58 |
| P05B-3F-1M 真实 QLoRA 训练 + 1N 推理验证 + 1O 质量评测 | ✅ | P05B-3F-1M/1N/1O 报告 |
| T09-13D 后端套件稳定性 | ✅ | T09-13D_* 报告 |

## 二、历史已确认的阻塞/未完成

| 问题 | 状态 |
|---|---|
| 记忆 12 条滑动窗口（M08 长期记忆丢失） | ⚠️ 已定位根因，**未修** |
| `max_tokens=128` 硬编码截断 | ⚠️ 已发现，**未修** |
| QQ 真实外接（NapCat 未运行） | ⚠️ BLOCKED |
| 正式 QLoRA 训练 READY=CONDITIONAL | ⚠️ 数据集人工复核 + 多轮记录结构阻塞（P05B-3F-1R） |
| `main` 未合并 R12/R13 | ⚠️ 结构性风险 |
| llama.cpp 卡死 | ✅ 已修复（`LLAMA_GRAPH_REUSE_DISABLE=1` + `-sps 0`），需固化 |

## 三、结论

- 历史上**主链路（核心/推理/记忆/知识/人格/训练/评测）验收通过率很高**。
- 长期未闭环的是**外围真实外接**（QQ/语音/Live2D/桌面/游戏/B 站/主动行为/MCP）与**两个代码级缺陷**（滑动窗口、max_tokens）及**主线合并缺失**。
