# T09-23 Windows Local Model Worker Implementation Report

## Git Baseline

- Synced cloud commit: `fa7221dd1bb00728d5c4755781f43c1806285e50` (`docs(worker): add cloud API contract`).
- Cloud bundle SHA256 matched: `23b3034ceef641967f3b8ba05d10202c1e94f8326c7c23b50326449664b24e49`.
- Worker preservation commit: `0abfbcc`.
- Migrated worker commit: `bae0801` before the final contract-alignment changes.
- T09-23D canary support/report commit follows after validation.

## R4 Config Compatibility Fix And Auth Retry (RESOLVED)

R4 fixed the Windows worker config loading and re-ran the Cloud canary with a fingerprint-verified token. The root cause of the R2 401 was a config-variable mismatch: the worker read `INABA_SERVICE_TOKEN` / `INABA_LOCAL_LLM_BASE_URL`, but the config supplied `INABA_SERVICE_TOKEN_FILE` / `INABA_LOCAL_INFERENCE_BASE_URL`.

- Windows token fingerprint: computed as UTF-8 BOM stripped, whitespace trimmed, SHA256, printed only `first12...last12` and length. Length 64; partial fingerprint `c679a9981574...b5eef53f48ee` MATCHES the Cloud fingerprint. Token value and full hash were never printed.
- Config fix (`apps/local_model_worker/config.py`): token priority `INABA_SERVICE_TOKEN_FILE` (read file, strip BOM/whitespace, clear error `WORKER_TOKEN_FILE_NOT_FOUND` if missing) -> fallback `INABA_SERVICE_TOKEN`; local inference URL priority `INABA_LOCAL_INFERENCE_BASE_URL` -> fallback `INABA_LOCAL_LLM_BASE_URL`; Cloud base `INABA_CLOUD_BASE_URL=https://wmtewi.space/tewi`.
- Exact API paths (`apps/local_model_worker/client.py` `build_api_url`/`preview_api_urls`), no duplicate `/tewi`, no missing prefix: `GET https://wmtewi.space/tewi/api/workers`, `POST .../api/workers/register`, `POST .../api/workers/{worker_id}/heartbeat`, `POST .../api/inference/jobs/claim`.
- External `.env.worker` rewritten with correct keys; `INABA_SERVICE_TOKEN=<token>` never written. Dry-run output reports route/method, `authorization_header_present: YES/NO`, `token_source: file/env/none`, never the token value.
- Tests: 28 focused worker tests + 16 regression tests PASS; Python compile PASS.
- Dry-run: `token_source=file`, `authorization_header_present=true`, routes correct, `cloud_contacted=false`.
- Register canary: PASS (HTTP 200, ~0.9 s). Heartbeat canary: PASS (HTTP 200, `DEGRADED`). Worker GET canary: PASS (HTTP 200, full `WorkerInfo`). 401 resolved: YES.
- Inference claim: NOT_REACHED - local inference port 18081 is non-responsive, so `--once` heartbeat `DEGRADED` and returned `LOCAL_INFERENCE_UNAVAILABLE` (not a failure) without claiming.
- Local inference: LOCAL_INFERENCE_UNAVAILABLE (port 18081 accepts connections but does not respond).
- Cloud integration: PASS. Production Core/Web, database, Nginx, NapCat/QQ were not changed.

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

The following are not implemented as Cloud Worker APIs and are not called: `mock_train`, `mock_eval`, `train_lora` dispatch, job heartbeat/lease renewal, job logs, and artifact registration. Local mock training/evaluation are CLI-only dry-runs; local mock artifact manifests stay on disk and are not uploaded.

## Files And Commands

- Worker package: `apps/local_model_worker/`
- CLI: `scripts/windows_worker.py`
- Runtime config example: `configs/local_worker.config.example.json`
- Environment template: `.env.worker.example`
- Local runtime config: `D:\inaba-local-model\worker\.env.worker`
- Status/dry-run: `python scripts/windows_worker.py --config D:\inaba-local-model\worker\.env.worker --status`
- Cloud registry diagnostic: `--get-worker`; Cloud canary: `--once`.
- Local mock tasks: `--mock-train` and `--mock-eval`; neither contacts Cloud or changes model weights.
- Cloud inference worker: `--once` or `--loop`; requires an approved Cloud URL and worker credential.

The model API URL is constrained to `http://127.0.0.1:18081/v1`; the worker opens no inbound listener. Secrets are read from `.env.worker` or a separate token file, excluded from config/report output, and redacted from summaries.

## Local Validation

- RTX 5090, 32,607 MiB VRAM; driver 581.29.
- Pinned `inaba-local-qwen` GGUF inference through the worker client: PASS, non-empty Chinese response in 446 ms. The temporary local server was stopped after the smoke, and port 18081 was released.
- Cloud token requirement guard: PASS; with no dedicated token file, CLI prints `WORKER_TOKEN_REQUIRED` without making a Cloud request.
- Worker config, PowerShell UTF-8 BOM parsing, redaction, fake Cloud contract, register/heartbeat, claim 204, claim-token completion/failure, outbound lifecycle, local inference success/offline, and local-only mock train/eval tests: PASS, 22 focused tests. The earlier full Worker/Cloud/GPU Worker regression run passed 46 tests with two third-party deprecation warnings.
- Python compile passes for worker package and CLI.
- Token file import: YES. Token contents were not printed or added to this report.
- Token file ACL: inherited permissions disabled; current Windows user granted read access.
- Cloud temporary export removal: YES (`TOKEN_TEMP_REMOVED` confirmed).
- R2 token reimport: PASS; only file existence and length were checked, never the contents.
- Secure SSH loopback tunnel (R2, historical): Core health returned HTTP 200; unauthenticated Worker API GET returned JSON HTTP 401. R4 uses the public HTTPS endpoint `https://wmtewi.space/tewi` (the loopback tunnel targets a stale backend and is no longer used).
- Register canary (R4): PASS, HTTP 200 in ~0.9 s.
- Heartbeat canary (R4): PASS, HTTP 200, `DEGRADED`.
- Worker GET canary (R4): PASS, HTTP 200, full `WorkerInfo`.
- 401 resolved: YES. The R2 401 was caused by a config-variable mismatch, fixed in R4.
- Inference claim: NOT_REACHED. Local inference port 18081 is non-responsive, so `--once` heartbeat `DEGRADED` and returned `LOCAL_INFERENCE_UNAVAILABLE` without claiming.
- Local inference: LOCAL_INFERENCE_UNAVAILABLE during this canary. A prior local GGUF smoke passed in 446 ms.
- Cloud temporary token export: removed and absence confirmed after reimport.
- Cloud integration: PASS. No Cloud production configuration, deployment, or data was changed.

## Credentials And Readiness

The service token lives at `D:\inaba-local-model\worker\service_token.txt`, outside the Git repository, with inherited ACLs removed. Its contents were never printed or committed; the worker env config points to that file via `INABA_SERVICE_TOKEN_FILE`. Do not copy a real token or its hash into this report or source control.

Canary outcome summary (R2): token reimported PASS; token printed NO; Cloud temporary file removed PASS; register FAIL (401); heartbeat FAIL/NOT ATTEMPTED; worker GET FAIL (401); 401 resolved NO; claim NOT_RUN; local inference LOCAL_SERVER_OFFLINE; Cloud integration FAIL; production touched NO; Nginx touched NO; NapCat/QQ touched NO.

Canary outcome summary (R4): token fingerprint MATCH (`c679a9981574...b5eef53f48ee`, length 64); token printed NO; config fix PASS; routes PASS; dry-run PASS; register PASS (200); heartbeat PASS (200, DEGRADED); worker GET PASS (200); 401 resolved YES; claim NOT_REACHED (local inference offline -> `LOCAL_INFERENCE_UNAVAILABLE`); Cloud integration PASS; production touched NO; Nginx touched NO; NapCat/QQ touched NO.

Real LoRA/QLoRA training remains NOT READY: PyTorch training dependencies, training scripts, datasets, and evaluation sets are absent. `mock_train` and `mock_eval` are strictly local-only.

Production Core/Web, database, Nginx, NapCat, QQ login, and QQ messaging were not touched.
