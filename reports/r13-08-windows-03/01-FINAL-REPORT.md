# R13-08 Windows-03 joint acceptance

**Verdict: READY_FOR_REAL_PROVIDER_TEST.** This is a gate for the next isolated, explicitly authorized test, not approval
for production or a paid call in this round.

- Native Windows OpenSSH with strict existing-host-key verification connected. SCP verified all 13 handoff
  SHA256 entries and Git ancestry. The immutable cloud delivery is `130585831cad135bf1fed4fbd7fd6be9d336ba8d`.
- Running isolated Core and Web revision: `c88c51f75452b574be0d63ff3065bb2956b18a72`; PostgreSQL revision `20270103_0043`.
- Cohort runtime revision: `d14774d619497b2de90e4dbb3e9d64437d1edcd0`. Fixture fix: `eca91f77dc14c1081db1d4cf3e8a133e2dea6a20`; selected document/HTTP timeout fix: `c88c51f75452b574be0d63ff3065bb2956b18a72`.
  Isolated controlled promotion: `PASS`. Final report SHA is recorded by Git.
- R13-08 Worker first registration, persisted token and token reuse on subsequent start were verified.
- Licensed capacity, real vendor accuracy and production failover were not tested.

| Check | Result |
| --- | --- |
| Minimum Web business flows | 3/3 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| LOCAL_ONLY | 30/30 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| EXTERNAL_ONLY | 20/20 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| HYBRID_AGENT | 40/40 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| HTTPS wire scopes | 7/7 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| Source identity and rejection (no generation required) | 20/20 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| Generated answers with exact source, UUID, version and chunk | 20/20 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| Deleted-document rejection | 5/5 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| Daily real Qwen / GTE-Web | 2/2 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |

## Remaining limitations

- The dominant matrix traffic was serial. A bounded two-user concurrency probe does not certify sustained capacity.
- Contract results apply only to the isolated synthetic HTTPS fixture, not a real vendor.
- Source identity checks combine exact search/excerpt UUID + version and rejection of old/foreign selections; selected-document chat answers are scored separately in the matrices.
- The live fixture distinguished target changes, grant revocation, pre-dispatch cancellation and in-flight cancellation. The separate revoke-after-reservation test instruments provider preparation in regression; it is not an additional deployed HTTPS test.
- The local model sometimes self-identifies as Qwen instead of the persona; the persona was not changed.
- A deliberately disconnected service blocks background admission; queued work resuming after recovery is not proof of an interrupted in-progress job retry.
- Long-text hybrid originally exceeded the configured per-request cost reservation and correctly degraded to local: H20, H25, H30, H35, H40. Bounded retests use a separate synthetic target, not a change to the default model's request budget.
