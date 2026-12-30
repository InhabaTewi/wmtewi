# 07 — 模型资产盘点（Model Asset Inventory）

模型目录：`<WORKSPACE>\models`

## 一、推理模型 Qwen3.5-9B（三种格式，≈44 GB）

| 格式 | 路径 | 大小 |
|---|---|---|
| GGUF F16 | `Qwen3.5-9B-gguf/...-F16.gguf` | 17.14 GB |
| GGUF Q8_0 | `Qwen3.5-9B-gguf/...-Q8_0.gguf` | 9.11 GB |
| HF safetensors（4 分片） | `Qwen3.5-9B-hf/...` | ~17.98 GB |

## 二、检索/嵌入模型 R12-C（gte，≈6.6 GB）

| 项 | 值 |
|---|---|
| 名称 | `R12-C-10-gte-Qwen2-1.5B-instruct` |
| 路径 | `<WORKSPACE>\models\R12-C-10-gte-Qwen2-1.5B-instruct` |
| 分片 | 2 个 safetensors |
| 大小 | ~6.62 GB |
| 用途 | 知识库/记忆检索嵌入（R12-C 验证检索前后对比） |

## 三、合计

- 总模型占用 ≈ **50.85 GB**。
- **QLoRA 适配器（adapter）未在 `models/` 本地存放**——训练产物在训练目录/云端（P05B-3F-1M 产物）。

## 四、推理配置要点

- 本地 llama.cpp：历史卡死 → 已用 `LLAMA_GRAPH_REUSE_DISABLE=1` + `-sps 0` 修复（R13-04）。
- 服务器预设：`-ts 10,9,11 -ub 1024 -b 2048`（`r12c_model_service.py`）。
- **缺陷**：`max_tokens=128` 硬编码截断（见 04 章 A5）。

## 五、云端可见性（详见 09 章）

- 模型**文件仅在 Windows 端**，云端只有**模型元数据**（`/admin/local-model/model-versions`），云端无法直接加载权重做推理。
