# 01 — 执行摘要（Executive Summary）

任务编号：**WMTEWI-R13-05-WINDOWS-01**
任务名称：未梦 AI 系统全功能研发进度审计及 Windows 运行环境核查
性质：**只读审计**（非新功能开发）
审计日期：2026-12-31（本机时间）
审计基线：主仓库 `<WORKSPACE>\wmtewi`（分支 `cloud-sync-fa7221d`，HEAD `0a3b1309a4`）

---

## 一、一句话结论

未梦 AI 系统的**核心对话/记忆/知识库/人格/QQ/训练全链路代码已基本建成**，其中“云端控制面 + Windows GPU Worker 推理 + Web 前端 + 对话实验室”主链路处于**可运行**状态；但**若干“外围”能力（Live2D 渲染、B 站、游戏智能体、MCP、主动行为）仍停留在设计/未实现**，**主分支 `main` 严重滞后**（仅含 T01–T06），且**真实外接（NapCat/QQ 真实登录、云端生产推理可见性、正式 QLoRA 训练）仍受环境与流程门禁阻塞**。

## 二、核心数字（详见后续章节）

| 指标 | 值 |
|---|---|
| 本地 <WORKSPACE> 目录总数 | 39 |
| 其中 Git 仓库/工作树 | 16（1 主仓库 + 15 worktree） |
| GitHub 远程分支（origin） | 26 |
| 本地分支 | 40 |
| 主分支 `main` 状态 | 仅 T01–T06，滞后全部 R12/R13 分支 7–58 提交 |
| 功能清单总条目（A–P） | **345**（A20+B12+C9+D25+E25+F30+G24+H18+I28+J15+K24+L20+M13+N35+O23+P24） |
| 已实现/可用（粗估 L3+） | 约 200 条（主链路完整） |
| 未实现/仅设计 | 约 90 条（Live2D 渲染、B 站、游戏、MCP、主动行为等） |
| GPU | RTX 5090，32607 MiB，当前仅用 3126 MiB（空闲） |
| 模型资产 | Qwen3.5-9B（F16/Q8_0 GGUF + HF）≈44 GB + R12-C 1.5B gte ≈6.6 GB |
| 运行中的服务 | 云端 Core（SSH 隧道 25116）、2×GPU chat worker、3×vite web、2×heartbeat |

## 三、最完整的代码基线

- **`integration/wmtewi-r13-03-rc2`（`ad5a86a`，+47 提交）** 与 **`evaluation/wmtewi-r13-04-persona-v5`（`2779e22`，+58 提交）** 是当前**功能最全**的提交链顶端。
- 当前**实际运行**的基线：云端 RC2 Core（经 SSH 隧道 `127.0.0.1:25116`）+ 本地 `wmtewi-r13-03-rc1` 的 `gpu_chat_worker`（worker-id `r13-web-01`）+ `wmtewi-r13-03-rc2` 的 web（5176）。

## 四、用户现在“真正能用”什么

1. **Web 对话**（`/api/chat`，经 GPU worker 本地推理，模式 LOCAL_ONLY/EXTERNAL_ONLY/HYBRID_AGENT）。
2. **记忆工作区**（`MemoryWorkspace`，含安全编辑/审计/修订）。
3. **知识库 RAG 检索**（`SearchConsole`，含爬虫任务、证据溯源）。
4. **角色卡库 + 对话实验室**（卡导入导出 CCV3、发布/回滚、绑定、Provider 配置）。
5. **本地模型训练控制台**（数据集/训练任务/评测运行/模型版本，管理端）。
6. **用户管理/RBAC、固定问答、图谱记忆**（Neo4j）。

**不能真正用**（仅有代码/UI，缺真实外接或未运行）：QQ（NapCat 未运行）、语音（缺真实 ASR 流式接入）、Live2D 渲染、桌面/游戏智能体、B 站、主动行为、MCP。

## 五、Top 问题（详见 14 章）

1. `main` 分支严重滞后，R12/R13 全部功能未合并，存在代码分散/待整合风险。
2. 记忆 12 条滑动窗口导致长期记忆丢失（R13-06 已定位为 M08 根因，未修）。
3. 本地推理 `max_tokens=128` 硬编码截断（R13-03 W02 发现，未修）。
4. QQ 渠道代码完成但 NapCat 未运行，真实外接未验证。
5. 云端看不到模型：模型文件仅在 Windows GPU 端，云端只有元数据。
6. 正式 QLoRA 训练 READY=CONDITIONAL（数据集人工复核未完成 + 多轮记录结构阻塞）。
7. GPU 长期空闲（当前仅用 ~3 GB / 32 GB），混合负载显存预算未落地。
8. llama.cpp 卡死历史（R13-04 已用 `LLAMA_GRAPH_REUSE_DISABLE=1` + `-sps 0` 修复，需固化到生产启动参数）。

## 六、交付物

- 15 份 MD 报告 + 1 份 Excel（29 工作表），位于 `reports/r13-05-windows-01/`。
- 脱敏后安全子集推送到分支 `audit/wmtewi-r13-05-windows-01`。
