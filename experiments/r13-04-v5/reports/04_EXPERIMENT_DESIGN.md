# 04 实验设计

> 受控消融实验：固定模型（Qwen3.5-9B Q8_0）与采样，仅改变人格结构（Core/Web/Style/few-shot），量化 V5 相对 V4 的效果。

## 1. 实验目标

回答 20 个核心问题（见 §16），核心是：V5 是否缩短普通聊天回答、哪种人格结构最有效、few-shot 是否必要/是否污染、采样是否改善自然度。

## 2. 实验组（11 组）

| 组 | 版本构成 | few-shot | 采样 |
|---|---|---|---|
| G0 | V4 Core + V4 Web | 否 | S0（temp=0） |
| G1 | V4 Core + V5 Web | 否 | S0 |
| G2 | V5 Core + V4 Web | 否 | S0 |
| G3 | V5 Core + V5 Web | 否 | S0 |
| G4 | V5 Core + V5 Web + Style-Lite | 否 | S0 |
| G5 | V5 Core + V5 Web + Style-Context | 否 | S0 |
| G6 | V5 Core + V5 Web + few-shot-12 | 是 | S0 |
| G7 | V5 Core + V5 Web | 否 | S1（temp=0.65） |
| G8 | V5 Core + V5 Web + Style-Lite | 否 | S1 |
| G9 | V5 Core + V5 Web + Style-Context | 否 | S1 |
| G10 | V5 Core + V5 Web + few-shot-12 | 是 | S1 |

- G0 为 V4 基线（固定保留）。
- S0：`temperature=0.0, top_p=1.0, max_tokens=2048, enable_thinking=false`。
- S1：`temperature=0.65, top_p=0.9, top_k=40, min_p=0.05, repeat_penalty=1.05, max_tokens=2048, enable_thinking=false`。
- S1 seed 完整性：phase1/phase4 用 seed=1；phase2 用 seed∈{2,3} 做稳定性验证。

## 3. 数据集

| 数据集 | 规模 | 用途 |
|---|---|---|
| H30 | 30 题 | 人工偏好逐字问题 |
| P70 | 70 题 | 上一轮历史单轮问题（逐字顺序） |
| N120 | 120 题（12 类 × 10） | 新增泛化，拆 N-DEV60 / N-HOLDOUT60 |
| K30 | 30 题（10 类 × 3） | 信息充分性（含关键信息点） |
| M08 | 8 会话 / 59 条 | 真实多轮 |
| M12 | 12 会话 × 8 轮 = 96 条 | 新增多轮 |

## 4. 推理阶段

| 阶段 | 规模 | 说明 |
|---|---|---|
| smoke | 33 | G0–G10 × 3 常见问题（单独保存） |
| phase1 | 2090 | 11 组 × 190 [H30+P70+N-DEV60+K30]；S1 seed=1 |
| phase2 | 720 | G7–G10 × 90 [H30+N-DEV60] × seed∈{2,3} |
| phase4 | 240 | 4 候选 × N-HOLDOUT60（HOLDOUT，不用于选候选） |
| phase5 | 620 | 4 候选 × 155 [M08 59 + M12 96]（真实多轮） |

正式推理合计 3670 条（不含 smoke/重试/诊断）。

## 5. 候选选择（§10.4）

- 仅用 phase1 + phase2 的 DEV 数据（`candidates_v5.py`），**绝不使用 HOLDOUT（phase4）反向挑选候选**。
- 最终 4 候选 = G0（V4 基线，固定）+ 最佳无示例 V5 + 最佳有示例 V5 + 一个有明显差异值得保留的 V5。

## 6. 关键约束

- 不训练、不合并 main、不强制推送、不覆盖上一轮实验分支。
- 不触碰生产/cloud/aliyun/QQ、不触碰端口 25116。
- 评价来源分离：AUTO_METRIC / RULE_FLAG / COPILOT_REVIEW / HUMAN_CONFIRMED / HUMAN_PENDING。
- 不得修改模型输出、删除困难样本、篡改分类或放宽标准。
