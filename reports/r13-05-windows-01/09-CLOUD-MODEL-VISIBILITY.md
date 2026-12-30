# 09 — 云端模型可见性（Cloud Model Visibility）

审计方法：经只读管理隧道（`127.0.0.1:11526`）调用云端管理 API（`_cloud_inspect.py`，管理账号 `<ADMIN>`），结合 `_cloud_paths.txt` / `_cloud_openapi.json` 全量 API 面比对。

## 一、云端可见什么

| 资源 | 云端 | 说明 |
|---|---|---|
| 模型元数据 | ✅ | `/admin/local-model/model-versions`、`/overview` 有 model_version 记录 |
| 数据集/训练任务/评测运行 | ✅ | `/admin/local-model/datasets|training-jobs|eval-runs` |
| Worker 注册/能力 | ✅ | `/api/workers/*`（worker-id、capabilities、heartbeat） |
| 模型权重文件 | ❌ | 权重在 Windows 本地 `<WORKSPACE>\models`，云端无 GGUF/safetensors |

## 二、为什么“云端看不到模型”

1. **模型文件物理上不在云端**——`Qwen3.5-9B`（F16/Q8_0 GGUF + HF）和 `R12-C gte` 均在 Windows GPU 端。
2. **云端仅有元数据**：model_version 的 `file_path` 是**远端 worker 路径**（Windows 侧），云端 Core 无法直接读取。
3. **推理执行在 worker**：云端 Core 只做路由 + 编排，把 `local_worker` 请求转给注册的 GPU worker（worker 才有权重）。
4. 历史根因：训练产物（QLoRA adapter）也未回传云端（在训练目录/云端训练 worker 侧）。

## 三、影响

- 云端**无法独立完成推理**，必须依赖 Windows worker 在线。
- 云端“模型版本”列表可能显示版本但无法直接验证权重可用性。
- 若 Windows worker 离线，云端 `local_worker` 模式全部请求失败（`not_configured` / no healthy worker）。

## 四、建议（供后续，非本次执行）

- 建立 worker → 云端 的**模型资产回传/校验机制**（路径 + checksum + 状态）。
- 云端 `/admin/local-model/model-versions` 增加“可用 worker / 权重可达性”状态列。
