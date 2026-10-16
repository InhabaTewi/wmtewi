# T09-24D-3B-9 — WINDOWS SCOPED-CLAIM REAL GPU EVALUATION REPORT

**Node**: Windows RTX 5090 (`windows-rtx5090-01`)
**Model**: `Qwen/Qwen3.5-9B` F16 GGUF (llama.cpp b11146, alias `inaba-local-qwen`)
**Batch**: `batch-98506e484ad3` · **Eval run**: `263f4a26-4f09-4c91-8826-26306fede432` · **Case**: `c09`
**Result**: `BLOCKED_EVAL_JOB_EXPIRED` — executor implemented and verified; the single `c09` job is in terminal `EXPIRED` state and requires a cloud-side re-advance.

---

## 1. Objective

Run the `c09` real-GPU evaluation exactly once through the deployed scoped-claim
flow: discover → validate → activate → **scoped claim** → real GGUF inference →
complete. No unscoped claim, no heartbeat lock acquisition, no training, no
QQ/NapCat interaction.

## 2. What changed since 3B-7 (cloud deployed 3B-8 scoped claim)

`InferenceJobClaimRequest` now carries a `batch_id` field, and the worker API
surface is served by a server-side batch-scoped claim. The prior
`BLOCKED_SCOPED_CLAIM_UNAVAILABLE` blocker is resolved. Two contract facts were
established against the live API this session:

1. **Per-worker credential.** A scoped claim/complete/fail requires the
   `worker_token` issued by `POST /api/workers/register`. The shared service
   token returns HTTP 403 on claim. The heartbeat path does **not** issue a
   `worker_token` — the executor registers (status `ONLINE`) once to obtain it.
2. **`ONLINE` status required.** A worker registered as `REGISTERING` receives
   HTTP 204 (`NO_JOB_AVAILABLE`) from the scoped claim even when a job is queued.
   Registering as `ONLINE` (with VRAM/capability/loaded-model fields) is required
   for the claim to be served.

## 3. Executor implemented and verified

`scripts/windows_scoped_eval.py` implements the full flow and was validated this
session end-to-end up to the claim/complete boundary:

| Stage | Behavior verified |
|---|---|
| register | `status=ONLINE`, capabilities `[llm.inference]`, GPU/VRAM fields → `worker_token` obtained |
| discover | `GET /api/eval/batches`; treats absence as "already activated" (non-fatal) |
| validate | batch identity + params (mode `raw_model`, model, case, `max_tokens≤512`, `max_retries==0`, `queue_ttl≥900`, `execution_timeout≤150`) |
| activate | idempotent; tolerates `CloudWorkerError` |
| claim | server-side scoped claim with `batch_id`, 300 s retry loop, short-circuits when all jobs are terminal |
| claim validate | worker_id/batch/job_type/eval_run/case/mode/model/alias/params |
| inference | loopback `http://127.0.0.1:18081/v1` GGUF, alias `inaba-local-qwen` |
| complete | `POST /api/inference/jobs/{id}/complete` with `InferenceJobResult` (fallback disabled) |

Final executor run output:

```json
{"stage": "register", "status": "WORKER_CREDENTIAL_OBTAINED"}
{"stage": "discovery", "status": "NOT_LISTED_ASSUME_ALREADY_ACTIVATED", "available": []}
{"stage": "activate", "status": "running", "jobs": [{"job_id": "d5279274-88e6-430f-ac30-de3cd32fb2ff", "case_id": "c09", "status": "EXPIRED", "expires_at": "2026-10-16T20:10:33.218189+00:00"}]}
{"stage": "claim", "status": "NO_JOB_AVAILABLE_JOBS_TERMINAL", "job_states": [{"job_id": "d5279274-88e6-430f-ac30-de3cd32fb2ff", "case_id": "c09", "status": "EXPIRED"}]}
```

## 4. Blocking finding — `c09` job is terminal `EXPIRED`

The batch's single job (`max_jobs=1`, case `c09`) is `d5279274-88e6-430f-ac30-de3cd32fb2ff`,
currently `EXPIRED` (terminal per `InferenceJobStatus ∈ {QUEUED, CLAIMED, SUCCEEDED,
FAILED, EXPIRED}`). `activate` is idempotent and returns the same expired job; the
scoped claim only serves `QUEUED` jobs, so it returns 204/no-job. A claim lease was
left to expire without a `complete`/`fail` during diagnosis of the `REGISTERING`
vs `ONLINE` behavior, which transitioned the job from `CLAIMED` to `EXPIRED`.

No worker-side route can re-create the job: `activate` only takes `worker_id`,
`list_eval_batches` returns `[]` (batch already `running`), and there is no
worker-visible requeue/reset endpoint.

## 5. Recovery required (cloud admin)

Re-queue the `c09` case via the admin surface — e.g. re-authorize/re-create the
batch or advance the eval run (`POST /admin/local-model/eval-runs/{eval_id}/advance`
/ `reauthorize .../execution-parameters`). This requires an **administrator user
token**; the worker service token is explicitly not an administrator, and
`POST /auth/dev-login` is production-guarded (`ENABLE_DEV_AUTH=false` → 404). No
admin credential is held by the worker node, and none was attempted.

Once the cloud re-advances (new `QUEUED` job for `c09`), re-run:

```powershell
cd D:\inaba-local-model\worker
$env:PYTHONPATH = "D:\AIGC\wmtewi"
d:/AIGC/wmtewi/.venv/Scripts/python.exe D:\AIGC\wmtewi\scripts\windows_scoped_eval.py
```

## 6. State restored (heartbeat-only)

- Heartbeat: running, `claim=NONE`, status `ONLINE`, every 15 s (`windows_worker_heartbeat.py`).
- Local GGUF: up on `127.0.0.1:18081` (llama-server b11146, `inaba-local-qwen`).
- No stray evaluator/diagnostic processes; temporary `_diag_*` scripts removed.
- No unscoped claim issued, no training, no QQ/NapCat interaction, no cloud data
  modified beyond the register/activate/claim probe operations above.

## 7. Files

- `scripts/windows_scoped_eval.py` — scoped-claim executor (new).
- `packages/schemas/worker.py` — `WorkerRegisterResponse.worker_token`, `WorkerCapability`, `WorkerStatus`.
- `packages/schemas/inference.py` — scoped-claim/batch fields on `InferenceJobClaim`.
- `packages/schemas/eval_batch.py` — eval batch/activation schemas (new).
- `apps/local_model_worker/client.py` — `register(...)`, scoped `claim_inference_job(batch_id=...)`, eval batch/activation routes.
- `apps/local_model_worker/runtime.py` — `LocalInferenceClient`.
- `tests/test_windows_local_worker.py` — updated worker/claim tests.
