# WMTEWI R12-C-22 Worker Recovery

## Observed state

During the 61-sample runtime observation, the existing Worker identity was `ONLINE` in all 61 observations. The expected Qwen model identity was present in every sample, and heartbeat age ranged from 0.121 to 15.332 seconds. The Worker identity remained stable. No credential was read, copied, re-registered, rotated, or revoked.

## Recovery contracts tested

The full suite passed (151 tests); the targeted recovery suite passed (27 tests). Existing tests cover disabling claims during a cloud outage, keeping claims disabled until heartbeat recovery, durable attempt journaling across restart, and preventing an already attempted Job from being retried.

## Live failure recovery status: PARTIAL

No live Worker process crash was injected. The Windows supervisor runs the Worker runtime, model manager, and optional SSH tunnel inside one supervisor process. Killing that process to simulate a Worker crash could also stop the model and tunnel; no independent process watchdog or dedicated restart task was verified. The active Worker and its protected credential were therefore left untouched.

This run establishes stable online operation and code-level claim/retry protections, but it does **not** establish automatic recovery after a real Worker process failure. A future test should use a separately controlled Worker harness or a verified restart mechanism, with the original identity and protected credential, and only after confirming there are no active Jobs.
