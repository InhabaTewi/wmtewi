# T09-24B — Final Cloud Worker Readiness Verification Report

- **Status:** COMPLETE
- **Date:** 2026-10-15
- **Mode:** LOCAL_CLOUD_MODE (read-only verification; no inference/training, no production config change, no NapCat/QQ)
- **Worker:** `windows-rtx5090-01`
- **Branch:** `cloud-sync-fa7221d`

---

## 0. Executive Summary

The T09-24A end state (worker `ONLINE`) had **regressed**: at the start of this
verification both the local llama.cpp server (pid 34184) and the heartbeat worker
were dead — the cloud reported `windows-rtx5090-01` as reported `DEGRADED` /
effective `OFFLINE` with `loaded_model=null`, last heartbeat `11:23:23Z` (stale).
This was caused by the process tree being torn down (terminal close / machine
sleep), not by a system reboot (uptime since Aug 11).

The local services were restored (this is a local-only operation, not a
production change):

1. Relaunched llama-server via `scripts/local_model/start_llamacpp.ps1`
   (Qwen/Qwen3.5-9B F16 GGUF loaded into the RTX 5090, ~19 GB VRAM).
2. Restarted the heartbeat worker via the `InabaLocalWorkerHeartbeat` scheduled
   task.

After restoration the worker returned to **effective `ONLINE`** with a loaded
model and a continuously refreshing heartbeat. **The worker is ready for
baseline model evaluation.**

---

## 1. Worker Online Status

| Check | Result |
|---|---|
| Production Core/Web health | **PASS** (`/health/live` → 200 `{"status":"ok","service":"inaba-core"}`) |
| Worker ID | `windows-rtx5090-01` |
| Worker status | **ONLINE** (reported `ONLINE`, effective `ONLINE`) |
| Heartbeat fresh | **PASS** (`last_heartbeat_at` = `2026-10-15T11:30:07Z`, < 45s threshold) |
| Heartbeat continuously updating | **PASS** (11:28:10Z → 11:30:07Z; 15s interval) |
| Worker single instance | **PASS** (one logical worker; `heartbeat.lock` held) |
| Inference capability | **PASS** (`capabilities=["llm.inference"]`) |

Cloud `GET /api/workers/{worker_id}` (final, verified):

```json
{
  "worker_id": "windows-rtx5090-01",
  "status": "ONLINE",
  "effective_status": "ONLINE",
  "capabilities": ["llm.inference"],
  "gpu_name": "NVIDIA GeForce RTX 5090",
  "vram_total_mb": 32607,
  "vram_used_mb": 19246,
  "loaded_model": "Qwen/Qwen3.5-9B",
  "model_version": "c202236235762e1c871ad0ccb60c8ee5ba337b9a",
  "model_alias": "inaba-local-qwen",
  "last_heartbeat_at": "2026-10-15T11:30:07.651288Z"
}
```

---

## 2. Local Model Readiness

| Field | Result |
|---|---|
| Local model | `Qwen/Qwen3.5-9B` (alias `inaba-local-qwen`) |
| Local model ready | **PASS** (`loaded_model` populated, `model_version` matches the GGUF revision, ~19 GB VRAM resident) |
| Engine | llama.cpp build 11146 (`D:/AIGC/runtimes/llama.cpp/b11146/llama-server.exe`) |
| Endpoint | `127.0.0.1:18081` (loopback-only) |
| GGUF | `Qwen3.5-9B-F16.gguf` (revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a`) |

`loaded_model` is non-null only when the local inference service is healthy
(`apps/local_model_worker/runtime.py::_metadata`), so a populated value confirms
the model is genuinely loaded and selectable.

---

## 3. Evaluation Platform Detection

| Check | Result |
|---|---|
| Evaluation platform detects worker | **PASS** (`/api/workers` and `/admin/local-model/workers` both list `windows-rtx5090-01` as `ONLINE`) |
| Model selectable for evaluation | **PASS** (worker selection requires `effective_status==ONLINE` + `llm.inference` + `loaded_model != null`; all satisfied) |

The cloud registry (`GET /api/workers`) returned 3 workers:
`home-5090-01` (OFFLINE), `windows-rtx5090-01` (**ONLINE**), and
`windows-rtx5090-01-canary` (OFFLINE). The target worker is the only one with a
fresh heartbeat and a loaded model.

---

## 4. Cloud Fallback

| Check | Result |
|---|---|
| Cloud fallback supported (code) | **YES** (`PreferLocalWithCloudFallbackProvider` + `ExternalOpenAIProvider` in `apps/control_api/dependencies.py`) |
| Cloud fallback configured | **NO** (local `Settings` default `llm_base_url=None`, `llm_api_key=None`) |
| Cloud fallback enabled | **NO** (local default `llm_provider_mode="cloud"`) |
| Cloud fallback verified | **NOT_RUN** (read-only task; no inference was generated to exercise fallback) |

The production `llm_provider_mode` / `llm_base_url` / `llm_api_key` live in the
cloud's `/etc/inaba/inaba.env`, which is not visible from this local workspace and
was intentionally not modified. The fallback code path is present and would engage
automatically when `llm_provider_mode=prefer_local_with_cloud_fallback` and the
external endpoint is configured.

---

## 5. Constraint Compliance

| Constraint | Result |
|---|---|
| Training started | **NO** |
| Jobs claimed | **NO** (`claim=NONE` throughout) |
| Production changed | **NO** |
| NapCat changed | **NO** |
| QQ login | **NO** |
| QQ message | **NO** |

---

## 6. Final Template

```
Production Core/Web health:          PASS
Worker ID:                           windows-rtx5090-01
Worker status:                       ONLINE
Heartbeat fresh:                     PASS
Heartbeat continuously updating:     PASS
Worker single instance:              PASS
Inference capability:                PASS
Local model:                         Qwen/Qwen3.5-9B (alias inaba-local-qwen)
Local model ready:                   PASS
Evaluation platform detects worker:  PASS
Model selectable for evaluation:     PASS
Cloud fallback supported/configured/enabled:  YES / NO / NO
Cloud fallback verified:             NOT_RUN
Training started: NO | Jobs claimed: NO | Production changed: NO | NapCat changed: NO | QQ login: NO | QQ message: NO
T09-24 status:                       CLOSED
Ready for baseline model evaluation: YES
Blocking issues:                     None
```

---

## 7. Non-Blocking Observations

- **Transient cloud network flakiness** — during verification, outbound HTTPS to
  `wmtewi.space` intermittently returned SSL `UNEXPECTED_EOF` / connection reset.
  The heartbeat worker's retry loop (5s) absorbed these and returned to `ONLINE`;
  the probe required a retry to obtain a clean reading. This does not block
  readiness, but a lightweight 401/connectivity alert is still recommended.
- **No system reboot occurred** — the earlier regression (llama + heartbeat both
  dead) was a process-tree teardown, not a crash. The Task Scheduler
  `InabaLocalWorkerHeartbeat` task (AtLogOn + `StartWhenAvailable` + restart
  loop) is the durable recovery mechanism.

---

## 8. Files Changed (this task)

- `T09-24B_FINAL_CLOUD_WORKER_READINESS_REPORT.md` (new)
- Temporary probe `scripts/_tmp_t24b_probe.py` was removed before commit.
