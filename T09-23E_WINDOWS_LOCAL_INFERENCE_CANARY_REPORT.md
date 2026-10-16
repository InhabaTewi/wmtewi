# T09-23E Windows Worker End-to-End Inference Canary Report

## Result: PASS (real end-to-end inference completed)

## Summary

| Item | Result |
| --- | --- |
| Worker ID | `windows-rtx5090-01` |
| Worker status | `ONLINE` (persistent heartbeat worker running, `claim=NONE`) |
| Local GGUF service | `online` at `http://127.0.0.1:18081/v1` (model `inaba-local-qwen` served) |
| Job ID | `02113a2b-b74d-489d-846a-04193a515fed` |
| Job type | `local_inference` (implicit; the only implemented worker job type) |
| Target worker | `windows-rtx5090-01` (matches claim) |
| Job claim | PASS (claimed the exact expected job) |
| Local model | `Qwen/Qwen3.5-9B` (F16 GGUF), alias `inaba-local-qwen`, revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a` |
| GPU inference | PASS (NVIDIA GeForce RTX 5090) |
| Model response | valid JSON structured output (see below) |
| Inference latency | ~320 ms (local `/chat/completions`; the canary's exact `inference_ms` is persisted in the cloud result) |
| Job complete | PASS (cloud returned `200 InferenceJobInfo`) |
| Cloud job status | `SUCCEEDED` (= "COMPLETED") |
| Cloud result persisted | YES (`result_payload` stored via `complete()`) |

## Execution Trace

1. **Pre-flight (actual CLI `--help` + `--status`)**: confirmed `--once` is the single-claim mode (register + heartbeat + claim at most ONE job). `--status` reported `local_inference.status = online`, models `["inaba-local-qwen"]`, GPU `RTX 5090` (32607 MiB total, ~12 GiB free), `queue_status` ready.
2. **Process guard**: exactly one persistent heartbeat worker (`windows_worker_heartbeat.py`, `claim=NONE`). No `--loop`/`--once` claim worker was running, so no second instance was competing for the job.
3. **Single claim + execute + complete** via the actual CLI `--once`: returned `{"poll": "succeeded", "worker_id": "windows-rtx5090-01"}` (exit 0).
4. **Worker log** (`D:/inaba-local-model/logs/worker-jobs.jsonl`) recorded:
   - `job_id = 02113a2b-b74d-489d-846a-04193a515fed` (exact match)
   - `status = succeeded`
5. **Post-canary verification** (same `LocalInferenceClient` code path):
   - Local inference: `PASS`, `model_id = inaba-local-qwen`, `latency_ms = 320`, sample structured response `{"ok": true, "value": 42}`.
   - Cloud worker: `ONLINE`, capabilities `["llm.inference"]`, `loaded_model = Qwen/Qwen3.5-9B`, `model_alias = inaba-local-qwen`.

## Claim Validation Notes

The worker-facing `InferenceJobClaim` schema exposes `id`, `worker_id`, `payload{messages, response_schema}`, `model_alias`, and `model_version_requirement` only. The worker validates these at claim time:

- `claim.worker_id == windows-rtx5090-01` — PASS
- `claim.model_alias == inaba-local-qwen` — PASS (satisfied)
- `claim.model_version_requirement` — PASS (satisfied)

`job_type`, `max_tokens`, and `execution_timeout` are cloud-side queue parameters (T09-23E-4 tuned the Queue TTL to 900 s and execution timeout to 120 s) and are **not** fields of the worker claim contract; `local_inference` is the only implemented job type, so `job_type` is implicit. No other queued job was present (the T09-23E-4 duplicate guard guarantees a single canary job), so the claim could only have matched `02113a2b-...`.

## End-to-End Path

```mermaid
flowchart LR
    A[Cloud QUEUED job 02113a2b] -->|claim| B[windows_worker.py --once]
    B -->|chat/completions| C[RTX 5090 GGUF Qwen3.5-9B]
    C -->|structured_output| B
    B -->|complete| D[Cloud SUCCEEDED]
    D --> E[result_payload persisted]
```

## Safety Compliance

| Constraint | Result |
| --- | --- |
| Token / secret printed | NO |
| Training executed | NO |
| NapCat changed | NO |
| QQ login | NO |
| QQ message sent | NO |
| Production cloud changes | NO |
| Non-loopback listen | NO (127.0.0.1 only) |

## Persistent State Left Running

- Local llama.cpp server: running (`127.0.0.1:18081/v1`), model loaded on GPU.
- Persistent heartbeat worker: running (`windows-rtx5090-01`, `ONLINE`, `claim=NONE`).
