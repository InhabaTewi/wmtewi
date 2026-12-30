# WMTEWI R13-03-WINDOWS-05 — Section 三 GPU 就绪与受控临时预算调整报告

日期：2026-12-30（会话时间）
范围：分析 GPU 显存是否可承载本地 Qwen 模型、必要时做受控临时调整、建立独立测试配置与回滚记录。

## 结论

| 项 | 结果 |
|---|---|
| 本地 LLM 权重（原） | Qwen3.5-9B-F16.gguf = 17.14 GiB（17555 MiB） |
| 当前空闲显存 | 17417 MiB（`nvidia-smi`：32607 total / 14685 used / 17417 free） |
| F16 全量 GPU 卸载 | **不可能**（权重 17555 > 空闲 17417，且未计 KV/计算缓冲） |
| 受控调整方案 | 量化 F16 → **Q8_0**（近无损 8 位），实测可加载 |
| Q8_0 权重 | 9.11 GiB（9332.7 MiB），sha256 `5e509ad68315cc94bd91d689b30761c98d33d1d4037bb54b90d30ca5d7c9ec9b` |
| Q8_0 实测加载峰值 | **8872 MiB**（加载后 used 14685→23557，free 8545 MiB） |
| Q8_0 生成校验 | 中文正常、自报 "Qwen3.5"、算术正确（Python httpx + UTF-8） |
| 独立测试配置 | `configs/gpu-pool-5090-test.json`（qwen-test 改指 Q8_0，budget 11264，ctx 8192） |
| 安全预留 | 保留 2048 MiB（`MultiModelManager.reserve_mib = 2048` 未改） |

## 1. 为什么预算调整不够：F16 物理超限

原 `qwen-test` 预算为 20480 MiB。即使把预算调到"合理峰值"（约 18000 MiB），
F16 权重本身（17555 MiB）仍 **大于** 当前空闲显存（17417 MiB）。
`ModelServiceManager._spawn` 硬编码 `--n-gpu-layers 99`（全量卸载），
全量卸载 F16 需 ~18500–19500 MiB，远超当前空闲。因此：
- 关闭系统/远程桌面进程不可行（dwm.exe / AweSun.exe 为系统/远程桌面，禁则不允许关闭）。
- 预算调整无法解决物理显存不足。
- 唯一不破坏 F16 精度、无需改动 Worker 代码的受控方案是 **量化到 Q8_0**（近无损，仍为"真实本地 Qwen 模型"）。

## 2. 量化（F16 → Q8_0）

- 工具：`<local-runtimes>/llama.cpp/b11146/llama-quantize.exe`（本工作区 llama.cpp b11146 自带）。
- 命令：`llama-quantize Qwen3.5-9B-F16.gguf Qwen3.5-9B-Q8_0.gguf Q8_0`
- 结果：model 17544.13 MiB → quant 9322.25 MiB（8.50 BPW），耗时 21.8 s。
- 产物：`<local-models>/Qwen3.5-9B/gguf/Q8_0/Qwen3.5-9B-Q8_0.gguf`（9786060640 字节 = 9332.7 MiB）。
- 架构：`Qwen3_5ForConditionalGeneration`（32 层，24 linear_attention + 8 full_attention，MTP 层），Q8_0 量化成功，加载时 "unused tensor blk.32.*" 为 MTP 冗余张量（正常）。

## 3. 实测加载峰值（已验证，非平均值）

用 `llama-server --n-gpu-layers 99 --ctx-size 4096` 手动加载 Q8_0（端口 25130）：
- 加载耗时 4.12 s，`/health` 返回 `{"status":"ok"}`。
- 显存：加载前 used 14685 / free 17417 → 加载后 used 23557 / free 8545。
- **加载峰值 = 8872 MiB**（含 ctx 4096 KV cache）。
- 生成速率：prompt eval ~238–371 tok/s，eval ~90–122 tok/s（RTX 5090）。
- 中文校验（Python httpx + `PYTHONUTF8=1`）：系统提示"始终使用简体中文回答"后正常输出中文。
  （PowerShell 内联中文经 `Invoke-RestMethod` 会出现 GBK 乱码，属测试通道编码问题，非模型问题。）

## 4. 独立测试配置（受控临时调整）

`configs/gpu-pool-5090-test.json` 为原配置的独立副本，仅 `qwen-test` 项变更：

| 字段 | 原值 | 测试值 | 依据 |
|---|---|---|---|
| weights | F16 GGUF | Q8_0 GGUF | F16 物理超限 |
| launch.model_sha256 | 88fbfd78… | 5e509ad6… | Q8_0 实际 sha256 |
| launch.ctx_size | 4096 | 8192 | Section 六 M08 ≥20 轮长上下文（KV 代价仅 ~256 MiB） |
| budget_mib | 20480 | **11264** | 实测峰值 8872 + ctx8192 KV ~256 + 计算余量 ≈ 9640，取 11264（~17% 安全余量，非"依据平均显存设极限"） |

准入计算（`MultiModelManager._admit`：`needed = budget_mib + reserve_mib`）：
- needed = 11264 + 2048 = 13312 MiB ≤ 当前 free 17417 MiB ✅
- 加载后 free ≈ 17417 − 8872 − 256 = 8289 MiB ≥ reserve 2048 ✅

原配置保持不变（sha256 `682D56840ED19ED0DD3DA4198469C28AA82A204E39CA80A6D58BF75BF28D2FD4`），
其内容已由 git 基线（8d705f6 / ad5a86a）固化，另留回滚记录见下。

## 5. 回滚记录与运行手册

- 原配置：`configs/gpu-pool-5090.json`（未改动，git 已固化，sha256 见上）。
- 独立测试配置：`configs/gpu-pool-5090-test.json`（新增，不改原文件）。
- 回滚动作：任何时刻删除/忽略测试配置即回到 F16 基线；若后续为运行 Worker 而临时替换，
  回滚 = 用 git `git checkout -- configs/gpu-pool-5090.json` 或恢复备份，Worker 重启即回到 F16 配置。
- 未修改：`gpu_manager.py` / `gpu_pool.py` / `gpu_local_providers.py` / `r12c_model_service.py`（`--n-gpu-layers 99` 等均未动）。
- 未取消：2048 MiB 安全预留。未绕过：GPU 资源保护（仍走 `_admit` 准入 + 加载后 `free_mib < reserve` 校验）。

## 6. 下一步（Section 四）

用独立测试配置通过完整链路（Core 25116 → Worker r13-web-01 → 本地 Qwen Q8_0）校验 V4 人格注入，
确认 LOCAL_ONLY 路由与模型请求包含 V4 core + Web add-on 人格后再进入 Section 五/六 人格实测。

## 禁则遵守

未关闭系统/远程桌面进程；未改 V4 人格；未启动训练；未接外部 Provider；未部署 NapCat；未合并 main；
未强推；未做大规模 GPU 调度架构重构；保留安全预留与原配置回滚记录。
