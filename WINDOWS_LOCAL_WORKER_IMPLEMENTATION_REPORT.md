# T09-23 Windows Local Model Worker Implementation Report

## Scope

Implemented an isolated outbound Windows worker for local inference and synthetic mock training/evaluation tasks. It does not run real training, download model files, expose a listener, or modify production Core/Web, Nginx, NapCat, or QQ.

## Git Baseline

- Branch: `cloud-sync-7d9bef9`
- Commit: `7d9bef94f13710bcbc75e5af8e9d166f8baaccc3`
- Working tree was clean before implementation.
- The provided cloud production release is newer than this local branch. No newer T09-22D bundle or commit is present in local refs; resynchronization is required before validating against the deployed API.

## Implementation

- Worker package: `apps/local_model_worker/`
- CLI: `scripts/windows_worker.py`
- Secret-free example config: `configs/local_worker.config.example.json`
- Local inference is constrained to `127.0.0.1` and uses OpenAI-compatible `/models` and `/chat/completions` routes.
- Outbound Cloud routes and registration/heartbeat paths are configurable. Defaults follow the T09-23 proposal and must be confirmed against the deployed Cloud release.
- `mock_train` writes only a synthetic JSON manifest; `mock_eval` returns per-case mock results. Neither trains or changes model weights.
- Logs contain generated summaries and metadata only. Tokens are read from separate files and are not printed.

## Readiness

- GPU: RTX 5090, 32 GiB VRAM; driver 581.29.
- Pinned local GGUF and llama.cpp server binary were present during preflight; the model SHA256 matched the manifest.
- Local server port 18081 was previously observed available; this implementation does not start the server.
- Cloud integration was not run. No dedicated T09-23 worker token or verified T09-22D API contract is available in the local baseline; existing legacy worker credentials are intentionally not reused.
- Real LoRA/QLoRA training remains out of scope and unavailable in the current environment.

## Validation

- Worker CLI dry-run: PASS; reports RTX 5090 and local inference state, and confirms no Cloud contact.
- Focused Worker plus existing GPU Worker regression tests: PASS, 41 passed. Coverage includes config, loopback restrictions, redaction, status, registration, heartbeat, poll, mock train/eval, inference success/unavailable, artifact checksum, Cloud endpoint paths, and missing-token guard.
- Local GGUF smoke: PASS; pinned `inaba-local-qwen` served a non-empty response through the new worker inference client in 446 ms. The process was started on `127.0.0.1` for the smoke and then stopped; port 18081 was released.
- Existing inference API key file and GGUF model file remained present. No local model weights were changed.
- Cloud integration: NOT RUN; no dedicated T09-23 token or verified deployed API contract was available.
- No production systems or Cloud endpoints were contacted.

## Blocking Issues

1. Import the newer T09-22D Cloud bundle and confirm worker registration, polling, heartbeat, log, completion, failure, and artifact schemas/routes.
2. Obtain an authorized dedicated worker token through the approved local secret-file process before Cloud integration.
3. Create the local runtime config and token files; do not reuse the existing inference/registry token.
4. Install a separate training environment and add real datasets/eval sets before any real training readiness claim.