# T09-24D-3B — Windows Evaluation Worker Readiness Report

- **Status:** COMPLETE
- **Date:** 2026-10-15
- **Mode:** LOCAL_PREP_ONLY (准备阶段；未调用 claim API、未领取/执行评测任务、未训练、未改动云端生产)
- **Worker:** `windows-rtx5090-01`
- **Branch:** `cloud-sync-fa7221d`

---

## 0. Executive Summary

本阶段目标是为即将进行的 **Qwen3.5-9B 真实 GPU 小批量评测** 恢复并确认 Windows
Worker 的可用状态，并补齐协议缺口。约束严格遵守：**只准备、不真正调用 claim API**，
未创建任何生产评测任务，未通过 claim 请求试探队列，未执行训练，未修改 QQ/NapCat，
未改动云端生产 Core/Web/数据库。

关键成果：

1. **根因修复（阻塞项已解决）**：Windows 系统 WinINET 代理（`http://127.0.0.1:10808`，
   当前已下线）被 httpx 通过默认 `trust_env=True` 继承，导致心跳 Worker 陷入持续的
   `cloud_unavailable / Cloud request timed out` 风暴。已为 `WorkerCloudClient` 与
   `LocalInferenceClient` 增加 `trust_env=False`，修复后 httpx 直达云端约 0.17s。
2. **Worker 恢复 ONLINE**：`windows-rtx5090-01` 持续心跳，`status=ONLINE`、
   `claim=NONE`，重启后 0 次 `cloud_unavailable`。
3. **本地模型就绪**：`inaba-local-qwen`（Qwen/Qwen3.5-9B F16 GGUF）已加载至 RTX 5090，
   仅绑定 `127.0.0.1:18081`，冒烟推理正确。
4. **评测合约兼容**：claim 合约仅暴露 `payload{messages, response_schema}` 与可选
   `model_alias` / `model_version_requirement`；Worker 完整支持。`max_tokens` 原本硬编码
   512，已改为可通过 `INABA_LOCAL_INFERENCE_MAX_TOKENS` 配置（默认 512，最小修复）。
5. **受控领取模式就绪**：`python scripts/windows_worker.py --once` = register + heartbeat +
   **至多领取 1 个任务** 后退出，为受控领取入口（本阶段未实际执行）。

---

## 1. Worker Online Status

| Check | Result |
|---|---|
| Worker ID | `windows-rtx5090-01` |
| Worker status | **ONLINE**（心跳日志 `status=ONLINE`，连续刷新） |
| Heartbeat continuously updating | **PASS**（15s 间隔，日志持续追加，无空窗） |
| Cloud authentication | **PASS**（`registered` 成功，无 401；服务 token SHA256[:8] = `90532b9c`） |
| Worker single instance | **PASS**（`InabaLocalWorkerHeartbeat` 计划任务 Running；一个逻辑 Worker = 启动器 pid 64308 + 解释器 pid 61604；`heartbeat.lock` msvcrt 独占锁） |
| Persistent heartbeat claim mode | **NONE**（`windows_worker_heartbeat.py` 仅心跳，claim 有意缺失） |
| `cloud_unavailable` since restart | **0**（重启后无任何临时错误） |

心跳日志尾部（实时）：

```json
{"event": "heartbeat", "worker_id": "windows-rtx5090-01", "status": "ONLINE", "claim": "NONE"}
```

---

## 2. Local Model Readiness

| Field | Result |
|---|---|
| Local model | `Qwen/Qwen3.5-9B`（alias `inaba-local-qwen`） |
| Local model ready | **PASS**（`/v1/models` 返回 `inaba-local-qwen`，`loaded_model` 非空） |
| Engine | llama.cpp build 11146（`D:/AIGC/runtimes/llama.cpp/b11146/llama-server.exe`） |
| Endpoint | `127.0.0.1:18081`（**loopback-only**，端口仅监听 127.0.0.1） |
| GGUF | `Qwen3.5-9B-F16.gguf`（revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a`） |
| Model meta | `n_params=9197093888`（~9.2B），`ftype=F16`，`size=18396352512`，`n_ctx=8192` |

| GPU | Result |
|---|---|
| GPU name | NVIDIA GeForce RTX 5090 |
| VRAM total | 32607 MiB |
| VRAM used (model loaded) | ~19086 MiB |
| VRAM free | ~13113 MiB |

本地推理冒烟（httpx，经 API key）：

```
HTTP 200, 0.65s, content "1+1 等于 2。"
usage {completion_tokens:9, prompt_tokens:22, total_tokens:31}, finish_reason stop
```

---

## 3. Evaluation Contract Compatibility

| Contract field | Worker 行为 | 结果 |
|---|---|---|
| `payload.messages` | 转发至 `/chat/completions` | **PASS** |
| `payload.response_schema` | 映射为 `response_format={"type":"json_schema",...}`，解析 JSON 结构化输出 | **PASS** |
| `model_alias`（可选） | 缺失时用默认 `inaba-local-qwen` | **PASS** |
| `model_version_requirement`（可选） | 不匹配时回 `MODEL_MISMATCH` 失败 | **PASS** |
| `max_tokens`（**非 claim 合约字段**） | 原硬编码 512；现可经 `INABA_LOCAL_INFERENCE_MAX_TOKENS` 配置，默认 512 | **PASS（最小修复）** |

说明（依据 T09-23E 第 44 行）：`job_type`、`model_id`、`max_tokens`、`execution_timeout`、
`evaluation_mode`、`eval_run_id`、`eval_case_id`、`retry` **均非 Worker claim 合约字段**，
仅存在于云端侧，Worker 无法逐任务接收。因此 `max_tokens` 不构成协议缺口；本次将其从硬编码
改为 Worker 侧可配置（默认 512），以满足小批量基线评测可能需要的更长输出，且不破坏任何既有
合约行为。

新增/补强的回归测试（共 7 个）：

- `test_cloud_client_does_not_inherit_system_proxy` / `test_local_inference_client_does_not_inherit_system_proxy`（proxy 修复回归）
- `test_runtime_executes_eval_shaped_claim_without_model_requirements`（评测形状 claim 解析）
- `test_runtime_rejects_mismatched_model_version_requirement`（MODEL_MISMATCH）
- `test_http_clients_apply_configured_timeouts`（job/connect 超时下发）
- `test_max_tokens_configurable_via_env` / `test_generate_forwards_configured_max_tokens`（max_tokens 配置）

---

## 4. Controlled Claim Mode

| Check | Result |
|---|---|
| Controlled claim mode | `python scripts/windows_worker.py --once`（register + heartbeat + **至多 1 个** claim + 执行 + 退出） |
| Controlled claim mode status | **READY**（未实际执行，符合“本阶段只准备”约束） |
| 运行前置条件 | 需在 `D:/inaba-local-model/worker` 目录下运行，使 `.env.worker` 解析为 `windows-rtx5090-01` + `https://wmtewi.space/tewi`（服务包装脚本 `Push-Location $WorkerDir` 已保证心跳路径正确） |

配置分层（已核实）：

- `D:/inaba-local-model/worker/.env.worker` → 生产 Worker：`INABA_WORKER_ID=windows-rtx5090-01`、`INABA_CLOUD_BASE_URL=https://wmtewi.space/tewi`、`INABA_SERVICE_TOKEN_FILE=<file>`。
- `d:/AIGC/wmtewi/.env.worker` → 本机开发配置：`home-5090-01` + `http://127.0.0.1:18151`（仅本机测试用，不影响生产 Worker）。

---

## 5. Constraint Compliance

| Constraint | Result |
|---|---|
| Claim API actually called | **NO**（本阶段未调用） |
| Production eval tasks created | **NO** |
| Queue probed via claim | **NO** |
| Training executed | **NO** |
| Unexpected job claims | **NO** |
| QQ / NapCat modified | **NO** |
| Cloud production (Core/Web/DB) modified | **NO** |
| New model downloaded / model reloaded | **NO**（复用已加载模型） |
| Tokens printed | **NO**（仅 SHA256[:8] 指纹） |
| Credentials written to Git | **NO** |

---

## 6. Final Template

```
Worker ONLINE:                       windows-rtx5090-01 (ONLINE)
Heartbeat continuously updating:     PASS (15s, 0 cloud_unavailable since restart)
Cloud authentication:                PASS (no 401; token fp 90532b9c)
Local GGUF service:                  PASS (127.0.0.1:18081, loopback-only)
Loaded model:                        Qwen/Qwen3.5-9B F16 GGUF (revision c202236...)
RTX 5090:                            32607 MiB (model ~19 GB resident)
Local inference smoke:               PASS ("1+1 等于 2。", 0.65s, finish_reason stop)
Evaluation contract compatibility:   PASS (messages + response_schema + optional model fields; max_tokens now configurable)
Controlled claim mode:               READY (--once, at most 1 job)
Persistent heartbeat claim mode:     NONE
Unexpected job claims:               NO
Training executed:                   NO
QQ/NapCat affected:                  NO
Cloud production modified:           NO
Ready for cloud evaluation enqueue:  YES
Blocking issues:                     None
```

---

## 7. Files Changed (this task)

- `apps/local_model_worker/client.py` — `WorkerCloudClient` 增加 `trust_env=False`
- `apps/local_model_worker/runtime.py` — `LocalInferenceClient` 增加 `trust_env=False`；`generate()` 使用可配置 `max_tokens`
- `apps/local_model_worker/config.py` — 新增 `max_tokens` 字段 + `INABA_LOCAL_INFERENCE_MAX_TOKENS` 环境映射
- `tests/test_windows_local_worker.py` — 新增 7 个回归/合约测试（35 passed）
- `T09-24D-3B_WINDOWS_EVALUATION_READINESS_REPORT.md`（本报告，new）

未提交敏感文件：`service_token.txt`、`.env.worker`、模型文件、API key、原始敏感日志均未纳入版本控制。
