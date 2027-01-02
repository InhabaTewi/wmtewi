# WMTEWI-R13-08-ALIYUN-02 final report

## Decision

**PARTIAL — cloud configuration is deployed, but direct Windows bootstrap is
blocked pending SSH identity and socket ownership verification.**

The Core and Web are on the matching deployed revision; the Worker binding,
bootstrap secret, GTE Bearer, socket mount and requested feature flags are
configured. The Core starts while Windows dependencies are offline, the
background runner waits safely, the actual rollback rehearsal passed, and
R13-07 remained healthy. The deployment host could not resolve
`AliyunServer2`, so remote UID/GID and host-key verification, safe SCP
retrieval, and actual Windows GTE connection are not established. No real
Worker/GTE business inference is claimed.

## Required answers

| # | Question | Answer |
|---:|---|---|
| 1 | Deployed Core SHA | `d14774d619497b2de90e4dbb3e9d64437d1edcd0` |
| 2 | Deployed Web SHA | `d14774d619497b2de90e4dbb3e9d64437d1edcd0` |
| 3 | Database revision | `20270103_0043` |
| 4 | Repeatable deploy/rollback mechanism | Yes; explicit R13-08 target controls, dry-run, backup verification, preserved Core, failure recovery, and a successful actual rollback/redeploy rehearsal. |
| 5 | R13-07 service health | Core health and Web build metadata checks passed after the R13-08 work; no R13-07 service or account was changed. |
| 6 | Core port | Yes, loopback `25236` to container `8080`. |
| 7 | Web port | Yes, loopback `25237`, path `/tewi/`. |
| 8 | Worker ID | Yes, `r13-08-web-01`. |
| 9 | Running `WEB_POOL_WORKER_ID` | Yes; runtime probe reports `WORKER_BINDING=READY`. |
| 10 | Formal Worker bootstrap created | Yes; protected and not consumed. |
| 11 | Core can read registration credential | Yes; secret file readability and value match were verified without printing it. |
| 12 | Windows can safely retrieve bootstrap | Not yet verified; SSH alias resolution, remote identity/host key and SCP were unavailable from this host. |
| 13 | Independent GTE socket directory mounted | Yes; dedicated directory is mounted read-only. Socket-only visibility was verified, not real GTE acceptance. |
| 14 | GTE Bearer configured and safely retrievable by Windows | Core injection and protected handoff copy match; safe Windows retrieval remains unverified pending SSH access. |
| 15 | `PERSONAL_GTE_ENABLED` | Yes, enabled in the running Core. |
| 16 | `PERSONAL_BACKGROUND_WORK_ENABLED` | Yes, enabled; dependency gating prevents offline task claims/retry exhaustion. |
| 17 | Windows-compatible probe | See the exact output below. |
| 18 | Seven SQLite failures | The focused file completed with 13 passed under SQLite 3.26.0; no failure remains in that group. |
| 19 | Git bundle/private handoff | Bundle and patch are in the separate offline delivery directory; credentials/configs are in the root-protected Windows handoff identity directory. |
| 20 | Can Windows directly start R13-08 now? | Not yet. First verify `AliyunServer2` UID/GID and host key, then set the socket directory owner and revalidate the probe before starting the tunnel/Worker. |

Exact probe output:

```text
CORE_SHA=d14774d619497b2de90e4dbb3e9d64437d1edcd0
WORKER_BINDING=READY
EXTERNAL_PROVIDER_CONFIGURATION=ENDPOINT_POLICY_PRESENT
ENABLED_PROVIDER_SCOPE=CONTRACT_ONLY
MODEL_MODE=PER_SESSION_DEFAULT_LOCAL_ONLY
REVERSE_GTE=PENDING
PERSONAL_GTE_ENABLED=True
PERSONAL_BACKGROUND_WORK_ENABLED=True
WEB_MANAGED_MODELS_ENABLED=True
```

No production switch, paid-provider call, R13-07 Worker/GTE change, bootstrap
consumption, or false online status occurred.
