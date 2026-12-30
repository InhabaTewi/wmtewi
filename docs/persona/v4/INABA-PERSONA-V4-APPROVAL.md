# 因幡未梦人格设定 V4 — 批准记录

> 本文件为独立审批记录，与运行时人格提示词分离。
> 完整人格规范见 `INABA-PERSONA-V4-FULL.md`；运行时人格基线见 `INABA-PERSONA-V4-CORE.txt`。

## 批准信息

| 项目 | 内容 |
|---|---|
| 人格版本 | V4 |
| 批准日期 | 2026-12-30 |
| 批准状态 | APPROVED |
| 批准人 | 用户（项目所有者） |

## 批准范围

- 用户已明确确认：**整体人格设定正确**。
- 该批准状态仅代表人格设定**内容**已获得用户确认。
- **不代表**允许自动修改生产环境、运行配置或训练模型。
- 不授权据此自动创建或激活正式 V5、修改当前正式激活的人格，或启动任何模型训练。

## 关于原文措辞

- 完整人格文件原文开头带有“人工审阅候选 · 未激活”字样，系按用户要求**保留原文**，未作改写。
- 用户已在后续对话中正式批准该设定。
- 最新批准状态以本记录为准：**APPROVED（2026-12-30）**。

## 原始来源

- 由用户在任务指令 WMTEWI R13-04-WINDOWS-01 中直接提供的完整 V4 人格设定正文（12 章节）。
- 关联仓库：`github.com/InhabaTewi/wmtewi`。
- 纳入版本管理的独立实验分支：`evaluation/wmtewi-r13-04-persona-optimization`。

## 文件完整性摘要（SHA-256）

| 文件 | 字节数 | SHA-256 |
|---|---|---|
| `INABA-PERSONA-V4-FULL.md` | 19631 | `7263838b0e947e263f504744bd1ec53fdbc6cffeed6c9432940f05dcd8c8b280` |
| `INABA-PERSONA-V4-CORE.txt` | 2161 | `eb02e98fab1ff70311d8034bfddefa6eecda5aad02f0c718e2525af97db0abfe` |
| `INABA-PERSONA-V4-CHANNELS.md` | 706 | `445e8ee9ddefc4b133091abb7163bb38596d5c7f8eaf6864807cbd2e83f4bc45` |

## 文件用途与边界

1. `INABA-PERSONA-V4-FULL.md` — 完整人格规范与评测依据，共 12 章节。
2. `INABA-PERSONA-V4-CORE.txt` — 第 11 章节核心人格提示词，运行时人格基线（不含渠道附加段）。
3. `INABA-PERSONA-V4-CHANNELS.md` — 第 11 章节渠道附加规则（Web / QQ 私聊 / QQ 群聊 / 语音）。
4. 本文件 — 审批记录，与实际运行提示词分离。

**约束**：不得将整篇完整人格文件直接作为每次模型请求的 system prompt；第 11 章节核心提示词仅作为运行时人格基线；章节说明、审核记录及历史案例不得当作当前用户真实记忆。
