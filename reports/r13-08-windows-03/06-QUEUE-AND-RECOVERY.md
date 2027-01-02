# Queue, cancellation and recovery

- Historical R13-07 job expired unclaimed after 30.033 seconds. Do not infer model/CUDA failure from that record.
- Current measured claim intervals: n=101, P50=253 ms, P95=502 ms, max=2264 ms.
  Expired jobs observed in traced records: 0.
- Inference cancellation: `PASS`. Cancellation returned durable
  `CANCELLED/JOB_CANCELLED` without saving a chat pair; the original HTTP response was
  `503`, not historical unclaimed expiration.
  Real audio and voice:
  `PASS`, 45014 bytes,
  12254 ms. Recorded job creation, claim and result windows
  do not reconstruct a separate model start timestamp.
- Candidate GTE link recovery: `PASS`.
- Retained previous Windows-02 baselines separately. This change: **407 PASS / 0 FAIL / 3 SKIP** for the
  managed routing suite and **8 PASS / 0 FAIL / 1 SKIP** for the managed Web/API suite. Production Web build and
  **42 PASS** frontend tests passed. Tests accidentally run once with the release `/tewi` env showed nine path
  expectation failures; the frontend tests were rerun under their default base, without weakening assertions.
  Real model and HTTPS rows are separate from automated regressions.
