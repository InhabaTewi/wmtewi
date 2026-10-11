# T09-23 Cloud Worker API Contract

## Export

- Latest cloud source commit exported: `8f5bffc86d0ab6585cd9ba4e145a19555a6186b5`.
- Bundle path: `/opt/inaba-t09-21c/source/cloud-t09-22d-latest.bundle`.
- Bundle SHA256: `6d8e2111c8670e93f48b4d04e003de37e1132bf6230130fcf44a53d8cd781c9f`.
- Bundle verification: PASS. The bundle records complete history.

## Authentication

All worker and inference-job API routes below are under `/api/` and require the shared Cloud service credential:

- Header: `Authorization: Bearer <SERVICE_TOKEN>`.
- Worker environment file: `.env.worker`, created locally from the committed `.env.worker.example` template.
- Worker setting: `INABA_SERVICE_TOKEN`, supplied out-of-band from the approved secret store and equal to the deployed Cloud `SERVICE_TOKEN`.
- Token required: YES.
- Actual token printed: NO.
- Per-worker token issuance/creation endpoint: WORKER_API_NOT_IMPLEMENTED. The current protocol uses the existing shared service token.

## Implemented Worker Registry

### Register

`POST /api/workers/register`

Request: `WorkerRegisterRequest`:

- `worker_id`: 1-128 characters matching `^[A-Za-z0-9][A-Za-z0-9._-]*$`.
- `status`: `REGISTERING`, `ONLINE`, `BUSY`, `TRAINING`, `DEGRADED`, or `OFFLINE`; defaults to `ONLINE`.
- `capabilities`: unique values from `llm.inference`, `llm.training`, `asr`, `tts`, and `vision`.
- Optional metadata: `gpu_name`, `gpu_count`, `vram_total_mb`, `vram_used_mb`, `vram_free_mb`, `loaded_model`, `model_version`, and `model_alias`.

Response: `WorkerRegisterResponse` with `worker: WorkerInfo`, `heartbeat_interval_seconds`, and `server_time`. `WorkerInfo` contains the registered metadata plus UUID `id`, `effective_status`, heartbeat/seen timestamps, and creation/update timestamps. Re-registering a worker ID performs an upsert.

### Heartbeat

`POST /api/workers/{worker_id}/heartbeat`

Request: `WorkerHeartbeatRequest`, which is the same metadata schema as registration without `worker_id` in the body.

Response: `WorkerHeartbeatResponse`, identical to `WorkerRegisterResponse`. Returns `404` if the path worker ID does not exist. The server computes `effective_status` as `OFFLINE` after the configured heartbeat timeout.

### Registry Diagnostics

- `GET /api/workers` returns `list[WorkerInfo]`.
- `GET /api/workers/{worker_id}` returns `WorkerInfo`, or `404` when absent.

## Implemented Local Inference Job Protocol

### Poll/Claim

`POST /api/inference/jobs/claim`

Request: `InferenceJobClaimRequest` with `worker_id` and optional `wait_seconds` from 0 through 15.

Response: `200 InferenceJobClaim`, containing job/request/trace UUIDs, `worker_id`, ephemeral `claim_token`, `lease_expires_at`, `payload`, optional `model_alias`, and optional `model_version_requirement`. `payload` contains non-empty `messages: list[dict[str, str]]` and `response_schema: dict`.

Returns `204` when the worker is missing, not effectively `ONLINE`, lacks `llm.inference`, lacks `loaded_model`, or has no queued job. The worker must not treat `204` as an error.

### Complete

`POST /api/inference/jobs/{job_id}/complete`

Request: `InferenceJobCompleteRequest` with `worker_id`, a 32-256 character `claim_token`, and `result`. `result` is `InferenceJobResult`: required `structured_output` plus optional `finish_reason`, token counts, `inference_ms`, `model`, `model_version`, and `engine`.

Response: `200 InferenceJobInfo`. Returns `404` for an unknown job and `409` for an invalid, expired, or wrong-worker lease.

### Fail

`POST /api/inference/jobs/{job_id}/fail`

Request: `InferenceJobFailRequest` with `worker_id`, a 32-256 character `claim_token`, and `error_code` from `WORKER_UNAVAILABLE`, `MODEL_UNAVAILABLE`, `JOB_EXPIRED`, `INFERENCE_TIMEOUT`, `INFERENCE_ERROR`, `INVALID_RESULT`, or `MODEL_MISMATCH`, plus a 1-512 character `error_message`.

Response and errors are the same as Complete. `InferenceJobInfo` exposes IDs, status (`QUEUED`, `CLAIMED`, `SUCCEEDED`, `FAILED`, or `EXPIRED`), target/claiming worker IDs, model requirements, optional result/error details, and timestamps.

## Not Implemented Worker APIs

- Job heartbeat/lease renewal: WORKER_API_NOT_IMPLEMENTED.
- Job log streaming or log append: WORKER_API_NOT_IMPLEMENTED.
- Artifact register/upload: WORKER_API_NOT_IMPLEMENTED.
- Worker API job dispatch for `mock_train`: WORKER_API_NOT_IMPLEMENTED.
- Worker API job dispatch for `mock_eval`: WORKER_API_NOT_IMPLEMENTED.
- Worker API job dispatch for `train_lora`: WORKER_API_NOT_IMPLEMENTED.

`local_inference` is the implemented worker job type through the inference claim/complete/fail protocol. The T09-22D administrator console has separate `/admin/local-model/*` mock training and evaluation routes, including `advance-mock`; they are user-admin APIs and are not a Windows worker contract. `lora`, `qlora`, and `full_finetune` are accepted training-method values in the console schema only; no worker training dispatch exists yet.

## Windows Sync

1. Transfer `/opt/inaba-t09-21c/source/cloud-t09-22d-latest.bundle` to the Windows development machine.
2. Run `git bundle verify <bundle-path>`.
3. Fetch the export with `git fetch <bundle-path> HEAD:refs/remotes/cloud/t09-22d`.
4. Inspect or branch from `cloud/t09-22d`, then synchronize the worker implementation to the implemented routes above.
5. Copy `.env.worker.example` to `.env.worker`; set `INABA_CLOUD_BASE_URL` to the Cloud API base including `/tewi` when applicable, and obtain `INABA_SERVICE_TOKEN` through the approved secret channel. Do not place a token in source control, a bundle, or logs.
6. Start with registration/heartbeat and local inference claim/complete/fail only. Do not implement training, evaluation, artifact, job-log, or lease-heartbeat calls until Cloud Core exposes them.

## Validation

- `PYTHONPATH=. pytest -q tests/test_worker_registry.py tests/test_inference_job_api.py`: PASS, 4 tests.
- Production services, database, Core, Web, Nginx, NapCat, and QQ were not changed for this export.