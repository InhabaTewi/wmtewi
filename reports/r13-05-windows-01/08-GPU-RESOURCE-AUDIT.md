# 08 — GPU 资源审计（GPU Resource Audit）

## 一、硬件

| 项 | 值 |
|---|---|
| GPU | NVIDIA RTX 5090 |
| 显存总量 | 32607 MiB（~32 GB） |
| 驱动 | 581.29 |
| 温度 | ~38 °C（空闲） |

## 二、当前占用（nvidia-smi 实时快照）

| 项 | 值 |
|---|---|
| 已用显存 | 3126 MiB（~3.05 GB） |
| 利用率 | ~2% |
| 加载的模型 | **无**（无 llama-server，无常驻推理权重） |

→ GPU **处于空闲状态**，32 GB 显存几乎未用。

## 三、GPU Worker 能力

- `apps/gpu_worker/` + `apps/local_model_worker/`：从云端核心拉取推理/训练任务。
- `scripts/windows_worker_capabilities.py` 上报能力：`llm.inference`、`model.training.qlora`。
- `scripts/windows_worker_heartbeat.py`：心跳上报。
- QLoRA（NF4）训练 + GGUF 推理均在 5090 上验证通过。

## 四、已识别问题

1. **GPU 长期空闲**：当前仅用 ~3 GB / 32 GB，无任务时浪费。
2. **混合负载显存预算未落地**：R13-03 曾评估“对话推理 + 训练并发”的显存预算，未固化为配置/策略。
3. llama.cpp 历史卡死（已修复，需将 `LLAMA_GRAPH_REUSE_DISABLE=1` + `-sps 0` 固化到生产启动参数）。

## 五、结论

- GPU 能力**已验证且可用**，但**当前未被充分使用**，处于待命状态。
- 若云端正式 QLoRA 训练启动，5090 可承接（需先解决 N 章“数据集人工复核”门禁）。
