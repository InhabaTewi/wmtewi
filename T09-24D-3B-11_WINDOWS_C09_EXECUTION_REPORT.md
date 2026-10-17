# T09-24D-3B-11 — WINDOWS RECOVERED BATCH REAL EXECUTION REPORT

**Node**: Windows RTX 5090 (`windows-rtx5090-01`)
**Model**: `Qwen/Qwen3.5-9B` F16 GGUF (llama.cpp b11146, alias `inaba-local-qwen`)
**Batch**: `batch-b37c1cc1ce43` · **Eval run**: `580c0002-d1b8-47f1-9bea-aceddcaa7146` · **Case**: `c09`
**Result**: `SUCCEEDED`

---

## 1. Objective

Execute exactly the recovered `c09` case end-to-end through the scoped-claim
flow, reusing the already-committed executor (`windows_scoped_eval.py`, commit
`34356ef`). No source changes, no cloud changes, no training, no QQ/NapCat.

## 2. Pre-execution checks (read-only)

| Check | Result |
|---|---|
| Worker ONLINE (heartbeat fresh, `claim=NONE`) | PASS |
| Local GGUF `http://127.0.0.1:18081/v1/models` → `inaba-local-qwen` | PASS |
| RTX 5090 present (32607 MiB total, 12505 free, driver 581.29) | PASS |
| Batch discoverable via `GET /api/eval/batches?worker_id=windows-rtx5090-01` | PASS |
| `batch_id == batch-b37c1cc1ce43` | PASS |
| `status == prepared` | PASS |
| `authorization_status == authorized` | PASS |
| `case_ids == ["c09"]` | PASS |
| `eval_mode == raw_model` | PASS |
| `target_worker_id == windows-rtx5090-01` | PASS |
| No other executor processing this batch | PASS |

### Authorized execution parameters (verified live)

| Param | Value | Expected | Match |
|---|---|---|---|
| max_tokens | 512 | 512 | ✓ |
| max_retries | 0 | 0 | ✓ |
| queue_ttl_seconds | 1800 | 1800 | ✓ |
| execution_timeout_seconds | 150 | 150 | ✓ |
| fallback | null (disabled) | disabled | ✓ |

## 3. Execution (single controlled run)

The executor ran `register(ONLINE) → discover → validate → activate → scoped
claim → GGUF inference → complete` in one flow with `--batch-id
batch-b37c1cc1ce43 --case-id c09`. No diagnostic claim was issued.

| Stage | Result |
|---|---|
| register | `WORKER_CREDENTIAL_OBTAINED` (per-worker `worker_token`, service token never used for claim) |
| discovery | `prepared`, eval_run `580c0002-...` |
| validate | `BATCH_OK` |
| activate | `running`, job `b4d9b249-f0ea-4aed-9206-5d2982475290` → `QUEUED` |
| scoped claim | `CLAIMED` — `batch_id=batch-b37c1cc1ce43`, `worker_id=windows-rtx5090-01`, `model_alias=inaba-local-qwen`, `model_version_requirement=c202236235762e1c871ad0ccb60c8ee5ba337b9a` |
| claim validate | `CLAIM_OK` |
| inference | `SUCCESS` |
| complete | `SUBMITTED`, cloud status `SUCCEEDED`, error_code `null` |

## 4. Real GPU inference result

| Field | Value |
|---|---|
| job_id | `b4d9b249-f0ea-4aed-9206-5d2982475290` |
| model_id (local alias) | `inaba-local-qwen` |
| finish_reason | `stop` |
| latency_ms | 592 |
| prompt_tokens | 23 |
| completion_tokens | 20 |
| total_tokens | 43 |
| structured_output | `{"speech": "月球", "actions": []}` |

The case question asked for the name of Earth's natural satellite; the model
answered **月球** (Moon) — correct. `raw_model` mode: no character card or
memory injected; `max_tokens` within 512; execution within 150 s; no external
fallback; no mock.

## 5. State restored

- Heartbeat worker: ONLINE, `claim=NONE`, 15 s interval.
- Local GGUF: still running on `127.0.0.1:18081`.
- No orphaned executor processes; temporary read-only discovery script removed.
- No orphaned lease (job completed with `SUCCEEDED`).
- No unscoped claim; no training; no QQ/NapCat interaction.

## 6. Result verification boundary

The worker-facing API exposes only `claim` / `complete` / `fail` for inference
jobs (no worker-visible job-read or eval-run scoring endpoint). The `complete`
response returned `status=SUCCEEDED, error_code=null`, confirming the result was
accepted and persisted server-side. Final scoring (`fixed_qa` comparison) is an
admin-only read and is therefore `NOT_VERIFIED` from this node — ready for cloud
verification.

## 7. Files

No source files changed this session; no new commit. Reused
`scripts/windows_scoped_eval.py` (commit `34356ef`).
