# T09-22 Worker Orchestration Design

The cloud is authoritative for datasets, jobs, evaluations, model metadata, and audit records. Windows workers are outbound-only and must not expose a public or loopback endpoint to the cloud.

Future worker contract:

- `GET /worker/jobs/poll`
- `POST /worker/jobs/{id}/heartbeat`
- `POST /worker/jobs/{id}/log`
- `POST /worker/jobs/{id}/complete`
- `POST /worker/jobs/{id}/fail`
- `POST /worker/artifacts/register`

Training transitions are `draft -> queued -> dispatched -> running -> succeeded|failed|cancelled`. T09-22 uses an administrator-triggered mock transition `queued -> running -> succeeded` only; it does not execute a GPU task or change production model routing.
