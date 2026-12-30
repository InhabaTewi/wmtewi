# 15 — 最终报告（Final Report）

任务：**WMTEWI-R13-05-WINDOWS-01** · 未梦 AI 系统全功能研发进度审计及 Windows 运行环境核查
结论：**只读审计完成**。核心主链路可运行，外围能力与主线合并存在明确缺口。

---

## 一、25 项最终问答

**Q1. 全功能总数是多少？**
A1. **345 项**（A20+B12+C9+D25+E25+F30+G24+H18+I28+J15+K24+L20+M13+N35+O23+P24）。

**Q2. L0–L6 各级别数量？**
A2. 按粗估（模块级综合）：L0 约 55（游戏 J15+MCP 部分+主动 L20+B 站 M13+Live2D 渲染部分）；L1 约 30（Live2D schema、主动 stub 等）；L2 约 30（语音 G、桌面 I、部分 D）；L3 约 55（记忆、GPU、部署运维、联网）；L4 约 150（核心推理/人格/Web/知识/QQ 代码/训练评测）；L5 约 25（主链路已测）；L6 约 0（无端到端生产全绿）。※ 精确到条目需逐条判定，明细见 Excel 05 全功能清单。

**Q3. UNKNOWN 数量？**
A3. 约 **20 项**（主要集中在依赖外部环境/生产侧才能判定的条目：QQ 真实外接、云端权重可达性、正式训练投产、语音流式后端等，标 BLOCKED/UNKNOWN）。

**Q4. 用户现在真正能用什么？**
A4. Web 对话（三模式）、记忆工作区、知识库检索、角色卡+对话实验室、本地模型训练控制台、用户管理/RBAC、固定问答、图谱记忆（见 01 章四节）。

**Q5. UI-only / backend-only / mock-only 分别是什么？**
A5. UI-only：Live2D 字段位、B 站、游戏（均无后端）；backend-only：fixed_qa、graph_memory、operations（仅管理 API，无独立 UI）；mock-only：无真正 mock，语音前端用 Web Speech 兜底。

**Q6. 最完整的代码基线是哪个？**
A6. 代码功能最全 = `integration/wmtewi-r13-03-rc2`（`ad5a86a`，+47）；评估/证据最全 = `evaluation/wmtewi-r13-04-persona-v5`（`2779e22`，+58）。

**Q7. 当前实际运行基线是？**
A7. 云端 RC2 Core（SSH 隧道 25116）+ 本地 `wmtewi-r13-03-rc1` 的 `gpu_chat_worker`（worker-id `r13-web-01`）+ `wmtewi-r13-03-rc2` web（5176）+ rc1 web（5173）。

**Q8. 模型资产有哪些？**
A8. `Qwen3.5-9B`（F16 GGUF 17.14GB + Q8_0 GGUF 9.11GB + HF ~17.98GB）+ `R12-C-10-gte-Qwen2-1.5B-instruct`（~6.62GB），合计 ~50.85 GB。

**Q9. RTX 5090 现状与用途？**
A9. 5090（32 GB），当前仅用 3126 MiB、利用率 2%，**空闲待命**；已验证 QLoRA(NF4) 训练 + GGUF 推理能力，但未承接常驻任务。

**Q10. 三模式（cloud/local_worker/fallback）真实情况？**
A10. 服务端 `ProviderRouter` 三模式 + Web `ChatMode` 三态均已实现并可用；但 `local_worker` 依赖 Windows worker 在线，`cloud`（external_openai）依赖外部 API key，`prefer_local_with_cloud_fallback` 依赖 failover 语义（T08-5/6 已验收）。真实可用性受“worker 在线 + 云端可达 + key 有效”三者约束。

**Q11. 长期记忆达到什么水平？**
A11. 具备记忆仓储/服务/工作区/图谱（Neo4j+Graphiti），但**长期记忆受 12 条滑动窗口限制**（M08 根因），深度召回差 → 判定 **L3（部分）**。

**Q12. QQ 系统缺口？**
A12. 代码（入站/出站/QR 登录/19 测试通过）完整，但 **NapCat 未运行** → 无真实账号收发，端到端未验证。

**Q13. 语音系统缺口？**
A13. TTS（Qwen3-TTS）+ 前端 Web Speech 已有；缺**流式 ASR、语音克隆、多说话人、实时打断**（无 stop/AbortController）。

**Q14. 桌面智能体能做什么？**
A14. R12-C 已实现桌面代理（`windows_r12c_supervisor.py` + local_model_worker + gte 调用门），核心验收完成；但**当前进程未运行（8765 未监听）**，实际不可用。

**Q15. Live2D / 直播 / 游戏 / 主动行为状态？**
A15. Live2D=仅 schema（L1）；直播=无；游戏=L0；主动行为=L0~L1（仅 stub）。

**Q16. 训练就绪度？**
A16. 真实 QLoRA 已跑通（1M 训练+1N 推理+1O 评测均 PASS），但**正式训练 READY=CONDITIONAL**（118 项数据集人工复核未完成 + v1.2 多轮记录与校验冲突）。

**Q17. 云端看不到模型的原因？**
A17. 模型**权重物理上在 Windows 本地**，云端只有**元数据**；推理由 worker 执行，云端不存权重（详见 09 章）。

**Q18. Top 10 问题？**
A18. 见 01 章五节 + 14 章（主线未合并、滑动窗口、max_tokens、QQ 外接、云端无权重、正式训练门禁、GPU 空闲、llama.cpp 参数未固化、302 脏文件、语音/外围能力缺失）。

**Q19. 需阿里云核实什么？**
A19. 见 13 章 10+ 项（生产版本、权重可达性、worker 健康、NapCat、adapter 回传、DB 迁移、部署拓扑、RBAC、密钥泄露面等）。

**Q20. 下一阶段任务是什么？**
A20. **R13-06**：修 M08 滑动窗口 + max_tokens 截断 + 固化 llama.cpp 参数 + 合并 rc2 到主线。

**Q21. 审计文件在哪？**
A21. `<WORKSPACE>\wmtewi\reports\r13-05-windows-01\`（15 MD + 1 Excel + 2 只读脚本 `_audit_inventory.py` / `_inventory_raw.json`）。

**Q22. git 同步状态？**
A22. 脱敏安全子集已推送到分支 `audit/wmtewi-r13-05-windows-01`（不含路径/token/凭据；未动 main、未合并、未强推）。

**Q23. 只读合规是否遵守？**
A23. ✅ 全程只读：未改业务代码/人格/激活状态/DB/生产配置；未发真实 QQ/外部消息；未合并 main；未强推；未删分支；未跑新推理/训练。

**Q24. 最核心的单一结论？**
A24. “核心对话/记忆/知识/人格/训练链路**已建成且可运行**，但**主线未合并 + 两个代码缺陷 + 真实外接缺失**是当前从‘可运行’到‘生产可用’的三重门槛。”

**Q25. 总完成度估分？**
A25. 核心主链路（A/B/C/D/E/N/O/P）≈ **L4（约 80%）**；全量 345 项综合 ≈ **L2.5~L3（约 55–60%）**，被外围能力（H/J/K/M/L 的 L0）拉低。

---

## 二、交付物核对

| 交付物 | 路径 | 状态 |
|---|---|---|
| 15 份 MD 报告 | `reports/r13-05-windows-01/*.md` | ✅ |
| 1 份 Excel（29 表） | `reports/r13-05-windows-01/WMTEWI-R13-05-WINDOWS-01-AUDIT.xlsx` | ✅ |
| 只读盘点脚本/结果 | `_audit_inventory.py` / `_inventory_raw.json` | ✅ |
| 脱敏推送 | 分支 `audit/wmtewi-r13-05-windows-01` | ✅ |
