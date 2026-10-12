# T09-23 Windows Local Model Worker Implementation Report

## Git Baseline

- Synced cloud commit: `fa7221dd1bb00728d5c4755781f43c1806285e50` (`docs(worker): add cloud API contract`).
- Cloud bundle SHA256 matched: `23b3034ceef641967f3b8ba05d10202c1e94f8326c7c23b50326449664b24e49`.
- Worker preservation commit: `0abfbcc`.
- Migrated worker commit: `bae0801` before the final contract-alignment changes.
- T09-23D canary support/report commit follows after validation.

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
- Secure SSH loopback tunnel: Core health returned HTTP 200; unauthenticated Worker API GET returned JSON HTTP 401.
- Register canary: FAIL; Cloud rejected the imported token with HTTP 401 before returning a registration response.
- Heartbeat canary: FAIL / NOT ATTEMPTED; registration authentication failed first.
- Worker GET canary: FAIL; authenticated read-only GET using only the imported token file returned HTTP 401. No inherited token environment override was present.
- 401 resolved: NO. The token-file-only request is rejected by the active Cloud Core.
- Inference claim: NOT_RUN. Authentication failed before any claim; local inference was offline and no model service was started.
- Local inference: LOCAL_SERVER_OFFLINE during this canary. A prior local GGUF smoke passed in 446 ms.
- Cloud temporary token export: removed and absence confirmed after reimport.
- Cloud integration: FAIL; stop here until the Cloud operator verifies that the recreated export matches the active `SERVICE_TOKEN` and authorizes another canary.
- SSH tunnel was closed after the failed canary. No Cloud production configuration, deployment, or data was changed.

## Credentials And Readiness

The R2 export was reimported to `D:\inaba-local-model\worker\service_token.txt`, outside the Git repository, with inherited ACLs removed. Its contents were not printed or committed. The worker env config points to that file. Cloud returned HTTP 401 for a file-only authenticated GET; verify the recreated export matches the active Cloud credential before another canary. Do not copy a real token or its hash into this report or source control.

Canary outcome summary (R2): token reimported PASS; token printed NO; Cloud temporary file removed PASS; register FAIL (401); heartbeat FAIL/NOT ATTEMPTED; worker GET FAIL (401); 401 resolved NO; claim NOT_RUN; local inference LOCAL_SERVER_OFFLINE; Cloud integration FAIL; production touched NO; Nginx touched NO; NapCat/QQ touched NO.

Real LoRA/QLoRA training remains NOT READY: PyTorch training dependencies, training scripts, datasets, and evaluation sets are absent. `mock_train` and `mock_eval` are strictly local-only.

Production Core/Web, database, Nginx, NapCat, QQ login, and QQ messaging were not touched.
