# T09-24D-3B-7 — WINDOWS AUTHORIZED BATCH EXECUTION REPORT

**Node**: Windows RTX 5090 (`windows-rtx5090-01`)
**Model**: `Qwen/Qwen3.5-9B` F16 GGUF (llama.cpp b11146, `inaba-local-qwen`)
**Result**: `BLOCKED_SCOPED_CLAIM_UNAVAILABLE`

---

## 1. Authorized batch (verified via real Worker API)

| Field | Value |
|---|---|
| batch_id | `batch-98506e484ad3` |
| eval_run_id | `263f4a26-4f09-4c91-8826-26306fede432` |
| eval_name | `T09-24D-3B-6 handoff c09 raw_model` |
| target_worker_id | `windows-rtx5090-01` |
| model_id | `Qwen/Qwen3.5-9B` |
| model_version_id | `29fa0499-8d4b-43b8-810f-6b55bb05d922` |
| dataset_id | `dataset-cde824d6db57` |
| case_ids | `["c09"]` |
| eval_type | `fixed_qa` |
| eval_mode | `raw_model` |
| authorization_status | `authorized` |
| status | `prepared` |
| max_jobs | 1 |

### Actual `execution_parameters`

| Param | Actual | Task expectation | Match |
|---|---|---|---|
| max_tokens | **2048** | 512 | ⚠️ MISMATCH |
| execution_timeout_seconds | 150 | 150 | ✓ |
| queue_ttl_seconds | 1800 | ≥900 (prefer 1800) | ✓ |
| max_retries | **1** | 0 | ⚠️ MISMATCH |
| character_card_id | null | — (raw_model) | ✓ |
| fallback | (n/a in params) | disabled | see §4 |

## 2. Checks performed (read-only)

| Check | Result |
|---|---|
| Worker ONLINE / heartbeat fresh | PASS |
| Batch discovery `GET /api/eval/batches?worker_id=windows-rtx5090-01` | PASS (HTTP 200) |
| Worker identity enforcement (server, not just query param) | PASS — `home-5090-01` returns `[]`; no token → HTTP 401 |
| Batch matches authorization (id / case / mode / model / worker) | PASS |
| Activation endpoint deployed (`POST /api/eval/batches/{batch_id}/activate`) | PASS (in OpenAPI) |
| **Atomic server-side scoped claim** | **FAIL — UNAVAILABLE** |

## 3. Blocking finding — no scoped claim

The deployed `/api/*` surface contains exactly these job/claim routes:

- `GET  /api/eval/batches` — discovery only
- `POST /api/eval/batches/{batch_id}/activate` — creates jobs, returns
  `EvalBatchActivationRead{jobs: [EvalBatchJobRead{job_id, case_id, status,
  expires_at, ...}]}` (no claim token)
- `POST /api/inference/jobs/claim` — body `InferenceJobClaimRequest{worker_id,
  wait_seconds}` (**no `batch_id`, no `job_id` filter**)
- `POST /api/inference/jobs/{job_id}/complete`
- `POST /api/inference/jobs/{job_id}/fail`

`InferenceJobClaimRequest` (deployed schema) has only `worker_id` and
`wait_seconds`. There is **no** batch-scoped or job-id-scoped claim parameter,
and **no** `/api/eval/batches/{batch_id}/claim` route. A claim returns the
oldest queued job regardless of batch; `batch_id` is only present in the claim
*response*, meaning a worker would have to claim first and filter client-side.

This violates the requirement: *"不能先领取任意任务，再依赖客户端过滤"* and
*"如果缺少安全的服务端批次过滤领取能力，停止执行，输出
BLOCKED_SCOPED_CLAIM_UNAVAILABLE"*.

## 4. Parameter discrepancies (secondary findings)

The authorized batch's `execution_parameters` differ from the task's assumed
constraints: `max_tokens=2048` (not 512) and `max_retries=1` (not 0). These were
not silently overridden; they are recorded here for cloud verification. They
would need explicit reconciliation before any execution, but the scoped-claim
gap already blocks execution.

## 5. Conclusion

`BLOCKED_SCOPED_CLAIM_UNAVAILABLE`. No activation was performed, no job was
created, no claim was issued, no inference run, no training, no QQ/NapCat
interaction, no cloud data modified.

**Required to unblock**: deploy a server-side scoped claim (e.g. a `batch_id`
filter on `InferenceJobClaimRequest`, or a dedicated
`POST /api/eval/batches/{batch_id}/claim`) that atomically limits claiming to the
authorized batch, plus reconcile the `max_tokens`/`max_retries` parameters.
