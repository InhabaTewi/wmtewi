# T09-24D-3B — WINDOWS REAL GPU EVALUATION EXECUTION REPORT

**Node**: Windows RTX 5090 (`windows-rtx5090-01`)
**Model**: `Qwen/Qwen3.5-9B` F16 GGUF (llama.cpp b11146, `inaba-local-qwen`)
**Latest round**: T09-24D-3B-5 — **`BLOCKED_MISSING_JOB_IDS`** (see §7)

---

## 1. Objective

Execute exactly two cloud-created evaluation jobs on the real RTX 5090 via a
controlled single-claim workflow:

| # | eval_case_id | evaluation_mode | job_id prefix | character_card |
|---|---|---|---|---|
| 1 | `c09` | `raw_model` | `ed67a73c` | — |
| 2 | `c03` | `full_dialogue` | `2d1e6397` | `card-7a2aa71e024b` |

Constraints honored: `local_inference` only (no cloud API fallback), no training,
no QQ/NapCat, no cloud DB writes, no unbounded claim loop, verify job identity
before executing.

## 2. Execution Environment

| Component | State |
|---|---|
| Worker `windows-rtx5090-01` | **ONLINE** (heartbeat continuous, log fresh) |
| Local model `inaba-local-qwen` | **Healthy** (`Qwen/Qwen3.5-9B` F16 GGUF, llama.cpp b11146, loopback `127.0.0.1:18081`) |
| Cloud `https://wmtewi.space/tewi` | **Reachable** (`/health/live` HTTP 200) |
| Heartbeat worker | Running (process tree 45600→64308→61604), `claim=NONE` |

## 3. Actions Performed

1. **Read-only verification** (no claim issued):
   - Worker ONLINE + `loaded_model` populated (cloud registry).
   - Local GGUF healthy (loopback model endpoint).
   - Single-instance check: no competing executor.
2. **Claim API audit**: confirmed the claim endpoint has **no `job_id` /
   `eval_case_id` / `evaluation_mode` filter** and **no read-only list-jobs
   endpoint** exposed to the worker. It returns the *oldest* queued job.
3. **Controlled runner** (`_tmp_eval_runner.py`, temporary): claims at most ONE
   job, verifies `job_id` prefix against the allow-list **before** executing,
   and only completes matching jobs. Any unexpected job is left to expire
   (safe release — no `complete`/`fail`).
4. **Claim attempts** (bounded, not a loop):
   - Attempt 1 → HTTP 204 (`NO_JOB_AVAILABLE`).
   - Attempt 2 → HTTP 204 (`NO_JOB_AVAILABLE`).

## 4. Findings

- The worker's local job log (`worker-jobs.jsonl`) contains **no record** of the
  two eval jobs being claimed or executed (only the historical canary job
  `02113a2b` from 2026-10-14).
- No other executor process exists on this node.
- Both controlled claims returned **204** (no queued, non-expired job for
  `windows-rtx5090-01`).

### Root cause

The jobs carry `queue_ttl = 180 s`. The mandatory pre-claim read-only
verification (worker status, model health, single-instance, config resolution)
plus runner authoring took longer than 180 s, so by the first claim the jobs'
queue TTL had elapsed and they are no longer claimable (EXPIRED). The claim
endpoint's `expire_due` step marks such jobs EXPIRED before the `QUEUED` lookup.

## 5. Conclusion

`CLOUD_REQUEUE_REQUIRED` — the two evaluation jobs are not in a claimable state
on the Windows node and cannot be executed this round. No cloud production data
was modified, no unexpected job was claimed/executed, no training was run, and
no QQ/NapCat interaction occurred.

**Recommendation**: the cloud re-creates the two eval jobs with a
`queue_ttl >= 900 s` (the `180 s` TTL is shorter than the required pre-claim
verification window), then re-runs the Windows controlled claim.

## 6. Final Result

| Field | Value |
|---|---|
| Worker status | ONLINE |
| Local model | `Qwen/Qwen3.5-9B` (healthy) |
| Jobs expected | 2 |
| Jobs claimed | 0 |
| Jobs completed | 0 |
| c09 raw_model | EXPIRED / NOT_RUN |
| c03 full_dialogue | EXPIRED / NOT_RUN |
| Real GPU inference | NOT_RUN |
| Actual model responses | N/A |
| Inference latency | N/A |
| Job complete API | NOT_RUN |
| Cloud scoring | NOT_VERIFIED |
| Cloud persistence | NOT_VERIFIED |
| Worker heartbeat restored | PASS (never stopped) |
| Worker claim mode | NONE |
| Unexpected jobs claimed | NO |
| Training executed | NO |
| QQ/NapCat affected | NO |
| Cloud requeue required | **YES** |
| Ready for cloud result verification | NO (jobs expired) |
| Blocking issues | `queue_ttl=180s` < required verification window → jobs EXPIRED |

---

## 7. Round T09-24D-3B-5 — `BLOCKED_MISSING_JOB_IDS`

The cloud (T09-24D-3B-4) reported that the two eval jobs were re-queued with a
fixed queue TTL. Execution **could not proceed**: the two new jobs' full UUIDs
and `expires_at` could not be obtained.

### Pre-execution health (read-only, no claim issued)

| Component | State |
|---|---|
| Worker `windows-rtx5090-01` | **ONLINE** (heartbeat continuous, `claim=NONE`) |
| Local model `inaba-local-qwen` | **Healthy** (`127.0.0.1:18081/v1` reachable) |
| Heartbeat worker process tree | Running (45600 → 64308 → 61604) |
| Competing executor | None |
| `max_tokens` | 512 (config default) |

### Why the job IDs were unobtainable

1. **No T09-24D-3B-4 cloud report** in the workspace, local git history, or
   remote git refs (verified via `file_search`, `git log --all`, `git ls-remote`).
2. **No worker-facing read-only endpoint** enumerates inference jobs. The control
   API exposes only `claim` (oldest-queued, no `job_id` filter, mutates state),
   `complete`, and `fail`.
3. **Admin-only endpoints** (`/admin/local-model/eval-runs`,
   `/admin/operations/reports`) require admin auth not held by the worker token.

### Decision

Per the task constraints: full UUIDs unobtainable → `BLOCKED_MISSING_JOB_IDS`;
claim API cannot filter by `job_id` **and** no read-only queue verification is
possible → stop, do not claim (claim mutates state and could inadvertently claim
an unknown production job).

No claim was issued. No training run. No QQ/NapCat interaction. No cloud data
modified.

### Recommendation

Provide the two re-queued jobs' **full UUIDs + `expires_at`** (from the cloud
T09-24D-3B-4 output) to the Windows node, or expose a read-only worker-scoped
list-jobs endpoint so the queue can be verified before claiming.
