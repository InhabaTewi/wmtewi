# T09-23 Windows Local Model Worker Implementation Report

## Git Baseline

- Synced cloud commit: `fa7221dd1bb00728d5c4755781f43c1806285e50` (`docs(worker): add cloud API contract`).
- Cloud bundle SHA256 matched: `23b3034ceef641967f3b8ba05d10202c1e94f8326c7c23b50326449664b24e49`.
- Worker preservation commit: `0abfbcc`.
- Migrated worker commit: `bae0801` before the final contract-alignment changes.
- Final changes are committed separately after verification.

## Actual Cloud Worker Contract

The client is aligned only to the implemented, service-token-protected API:

- `POST /api/workers/register`
- `POST /api/workers/{worker_id}/heartbeat`
- `GET /api/workers`
- `GET /api/workers/{worker_id}`
- `POST /api/inference/jobs/claim`
- `POST /api/inference/jobs/{job_id}/complete`
- `POST /api/inference/jobs/{job_id}/fail`

The client sends `Authorization: Bearer ...` in memory and uses the Cloud schemas for registry metadata, claims, completion, and failure. Empty claims use HTTP 204. Completion and failure include the claim token. Cloud URLs must use HTTPS except loopback test endpoints.

The following are not implemented as Cloud Worker APIs and are not called: `mock_train`, `mock_eval`, `train_lora` dispatch, job heartbeat/lease renewal, job logs, and artifact registration. Local mock training/evaluation are CLI-only dry-runs; local mock artifact manifests stay on disk and are not uploaded. Cloud integration has NOT RUN.

## Files And Commands

- Worker package: `apps/local_model_worker/`
- CLI: `scripts/windows_worker.py`
- Runtime config example: `configs/local_worker.config.example.json`
- Environment template: `.env.worker.example`
- Local runtime config: `D:\inaba-local-model\worker\local_worker.config.json`
- Status/dry-run: `python scripts/windows_worker.py --config D:\inaba-local-model\worker\local_worker.config.json --dry-run`
- Local mock tasks: `--mock-train` and `--mock-eval`; neither contacts Cloud or changes model weights.
- Cloud inference worker: `--once` or `--loop`; requires an approved Cloud URL and worker credential.

The model API URL is constrained to `http://127.0.0.1:18081/v1`; the worker opens no inbound listener. Secrets are read from `.env.worker` or a separate token file, excluded from config/report output, and redacted from summaries.

## Local Validation

- RTX 5090, 32,607 MiB VRAM; driver 581.29.
- Pinned `inaba-local-qwen` GGUF inference through the worker client: PASS, non-empty Chinese response in 446 ms. The temporary local server was stopped after the smoke, and port 18081 was released.
- Cloud token requirement guard: PASS; with no dedicated token file, CLI prints `WORKER_TOKEN_REQUIRED` without making a Cloud request.
- Worker config, redaction, fake Cloud contract, register/heartbeat, claim 204, claim-token completion/failure, outbound lifecycle, local inference success/offline, and local-only mock train/eval tests: PASS, 46 tests total including existing registry/inference API and GPU Worker regressions. Two third-party deprecation warnings remain.
- Python compile passes for worker package and CLI.
- No Cloud endpoints were contacted.

## Credentials And Readiness

A legacy shared `INABA_SERVICE_TOKEN` is configured locally in the ignored `.env.worker`, but it was intentionally not used. The dedicated `D:\inaba-local-model\worker\service_token.txt` file is missing, and the approved secret-store provisioning step was not performed. Cloud integration therefore remains NOT_RUN; do not copy a real token into this report or source control.

Real LoRA/QLoRA training remains NOT READY: PyTorch training dependencies, training scripts, datasets, and evaluation sets are absent. `mock_train` and `mock_eval` are strictly local-only.

Production Core/Web, database, Nginx, NapCat, QQ login, and QQ messaging were not touched.
