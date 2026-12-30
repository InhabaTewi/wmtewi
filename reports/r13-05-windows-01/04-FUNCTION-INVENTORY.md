# 04 — 全功能清单（Function Inventory A–P）

完成度等级（第 五 节标准）：
**L0 未开始 / L1 设计 / L2 部分实现 / L3 基础可用 / L4 完整实现 / L5 已测试 / L6 生产可用 / UNKNOWN 无法判定 / BLOCKED 受阻**

功能总条目：**345**（A20 + B12 + C9 + D25 + E25 + F30 + G24 + H18 + I28 + J15 + K24 + L20 + M13 + N35 + O23 + P24）

---

## A 核心模型推理（20 项）— 综合 L4~L5（主链路完整，1 项缺陷）

- **三模式路由**：`packages/providers/router.py` 的 `ProviderRouter` 支持 `cloud` / `local_worker` / `prefer_local_with_cloud_fallback`（服务端全局模式）；Web 每请求模式为 `LOCAL_ONLY / EXTERNAL_ONLY / HYBRID_AGENT`（`packages/schemas/chat.py` 的 `ChatMode`）。
- 提供方实现：`external_openai`（外部 API）、`local_worker`（本地 GPU worker）、`local_cloud_fallback` + `failover`（故障转移）。
- 上下文构建：`packages/context_builder/builder.py`（知识块 + 记忆 + 人格卡 + 系统提示）。
- 对话编排：`packages/chat/service.py`（ChatService：路由选择 → 知识检索 → 上下文 → 生成 → 追踪持久化）。
- 本地模型服务：`apps/local_model_worker/r12c_model_service.py`。
- **缺陷**：`ModelServiceManager.chat()` 硬编码 `"max_tokens": 128`，截断每次回复（R13-03-W02 发现，未修）。→ A5 判 **PARTIAL**。

## B 人格（12 项）— 综合 L4

- `packages/persona/`（repository/service，YAML 导入 + `/api/personas/{id}/active`）。
- `packages/character_cards/`（角色卡服务 + CCV3 导入导出）。
- `packages/dialogue_lab/capabilities.py`（能力枚举）。
- 结论（R13-04 1O）：基础模型本身即可经提示词自我识别为“未梦/兔妖怪/迷途竹林/因幡帝手下”，人格主要是提示词驱动；V4/V5 适配器边际收益小但真实。

## C Web 九大功能区（9 项）— 综合 L4（详见 05 章）

## D 记忆（25 项）— 综合 L3~L4（长期记忆有缺口）

- 文件：`packages/memory/`（repository、service、workspace、workspace_edit），`packages/graph_memory/`（neo4j_repository、graphiti_mapper、service）。
- 图谱记忆：Neo4j + Graphiti（T09-16~T09-19 迁移完成）。
- 记忆工作区：安全编辑/审计/修订/清除预览（`/admin/dialogue-lab/memory-workspace/*`）。
- **缺口（M08 根因）**：R13-06 `memory_diag` 决定性证明——**12 条消息滑动窗口**导致长期记忆丢失（深度 25 时召回仅 0.25，而全上下文 1.0）。窗口未调大。→ 长期记忆能力判 **PARTIAL**。

## E 知识库 RAG（25 项）— 综合 L4

- `packages/knowledge/`（embedding、repository、service），`packages/search_gateway/`（联网检索/爬虫/证据溯源）。
- 嵌入：R12-C `gte-Qwen2-1.5B` 模型（`<WORKSPACE>\models\R12-C-10-gte-...`，6.62 GB）。
- R12-C 17 已验证检索前后对比（相似度矩阵 + 根因），检索链路可用。

## F QQ（30 项）— 代码 L4，真实外接 BLOCKED

- 入站：`packages/channels/qq.py` + `/channels/qq/onebot/events`；出站：`packages/channels/outbound.py`。
- 应用：`apps/qq_broker/`、`packages/qq_login/`（QR 登录）。
- 测试：`tests/test_qq_channel.py` 19 项通过。
- **BLOCKED**：NapCat（OneBot 适配器）未运行，无真实 QQ 账号接入（R13-03 结论）。

## G 语音（24 项）— 综合 L2~L3

- TTS：Qwen3-TTS-12Hz-1.7B-VoiceDesign（WAV 24000 Hz mono PCM_16），前端 `SpeechPlayer` + 分段 `segment_speech_text`。
- 前端语音：`speech`（Web Speech API）引用 215 处（STT/TTS）。
- **缺口**：真实流式 ASR、语音克隆、多说话人、实时打断（A8 无 stop/AbortController）等未完成。→ 判 **PARTIAL**。

## H Live2D（18 项）— 综合 L1（仅 schema）

- 仅在 `packages/schemas/character_card.py`、`persistence/models.py`、`character_cards/service.py`、`dialogue_lab/capabilities.py`、`api.ts` 有 **Live2D 字段**（模型路径/表情等），**无渲染/直播/口型同步实现**。

## I 桌面智能体（28 项）— 综合 L2~L3（R12-C）

- `scripts/windows_r12c_supervisor.py`、`apps/local_model_worker/`、`feature/wmtewi-r12c-desktop-agent`（+23 提交）。
- R12-C 03 核心验收完成（桌面代理可经 gte 调用门）。当前无运行中的桌面代理进程（端口 8765 未监听）。

## J 游戏智能体（15 项）— L0

- 未发现任何游戏智能体实现（`game` 命中均为英文词/注释，`游戏` 0 命中）。

## K 联网 / MCP（24 项）— 联网 L3，MCP L0

- 联网检索：`packages/search_gateway/`（crawl 任务、run-due-dry-run、evidence）。**已实现**。
- **MCP：未实现**（`MCP` 命中均在 `node_modules` 类型声明，非业务代码）。

## L 主动行为（20 项）— L0~L1

- `proactive` 仅 4 处命中（`packages/schemas/chat.py` 1 处 + node_modules），无主动触发/关系维护实现。

## M B 站（13 项）— L0

- `bilibili` 仅 node_modules 命中，无业务实现。

## N 数据 / 评测 / 训练（35 项）— 综合 L4（正式训练 CONDITIONAL）

- 数据：`/admin/local-model/datasets`、`t09-25b` v1.1/v1.2 数据集（117/118 样本）、`_readonly_dataset_checksum_4b.py`。
- 评测：`/admin/local-model/eval-runs`、`windows_scoped_eval.py`、`windows_batch_eval.py`、R13-03/04 评测报告。
- 训练：`/admin/local-model/training-jobs`、`windows_training_worker.py`、`trainer_v2.py`、`canary_train.py`；真实 QLoRA 已跑通（P05B-3F-1M 成功 + 1N 推理验证 + 1O 质量评测）。
- **正式训练 READY=CONDITIONAL**：118 项数据集人工复核未完成；v1.2 多轮记录（6 条 multi-turn）与 `validate_training_record`(要求 len==2) 冲突（P05B-3F-1R 阻塞）。

## O GPU 资源（23 项）— 综合 L3~L4

- `apps/gpu_worker/`、`apps/local_model_worker/`、`scripts/windows_worker*`（heartbeat/capabilities/scoped_eval/training）。
- 能力同步 `windows_worker_capabilities.py`（`llm.inference` / `model.training.qlora`）。
- RTX 5090 已完整支持（NF4 QLoRA 训练 + GGUF 推理均验证）。
- **缺口**：混合负载显存预算未落地；GPU 长期空闲。

## P 多端部署运维（24 项）— 综合 L3

- `docker-compose.cloud.yml`、`deploy/`、`apps/operations/`（napcat/release 状态）、`bootstrap_admin.py`。
- Aliyun 生产：`inaba-core`（1515）+ 候选核心等；本地经 SSH 隧道接入。
