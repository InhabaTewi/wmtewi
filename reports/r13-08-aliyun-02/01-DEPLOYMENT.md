# R13-08 Aliyun-02 deployment

## Result

R13-08 Core and Web are deployed from the isolated runtime branch. The deployed
revision is `d14774d619497b2de90e4dbb3e9d64437d1edcd0`.

| Component | Result |
|---|---|
| Core container | `inaba-core-r13-08`, image `localhost/inaba-core-r13-08:d14774d6` |
| Core image ID | `e2b907f1fd59e1bf2426f440a3d67746517ca4d81f7430d930b99a55c67a8012` |
| Core bind | `127.0.0.1:25236 -> 8080` |
| Web bind/path | `127.0.0.1:25237/tewi/` |
| Web build SHA | `d14774d619497b2de90e4dbb3e9d64437d1edcd0` |
| Web app/API base | `/tewi/` and `/tewi` |
| Database | `20270103_0043`, unchanged |
| Core health | `/health/live` returned `{"status":"ok","service":"inaba-core"}` |
| Network | `wmtewi-r13-08-isolated` |

Web `build-info.json` and the Core OCI revision both report the full deployed
SHA. The running Core reports `WEB_POOL_WORKER_ID=r13-08-web-01`,
`WEB_MANAGED_MODELS_ENABLED=true`, `PERSONAL_GTE_ENABLED=true`, and
`PERSONAL_BACKGROUND_WORK_ENABLED=true`. Its GTE socket directory mount is
read-only.

The enabled managed-provider scope remains `CONTRACT_ONLY`; the model mode
remains local-only by default. No migration was applied, no paid provider was
called, and no production or R13-07 service was targeted.

## Deployment procedure

The R13-08-only control tools were built, dry-run, and executed with explicit
candidate/config/backup paths. Backup checksums and the PostgreSQL archive were
verified before deployment. The Web was rebuilt with the deployed SHA and
published to the existing R13-08 preview. No R13-07 container or port was
stopped.
