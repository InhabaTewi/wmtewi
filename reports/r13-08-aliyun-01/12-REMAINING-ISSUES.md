# Remaining issues and release gates

1. **Local Worker absent.** LOCAL_ONLY correctly did not fall back externally,
   but returned 503. HYBRID_AGENT cannot prove local final-answer control
   until a separate R13-08 Worker is registered and tested.
2. **Private GTE absent.** Upload explicitly reports indexing unavailable;
   private-document retrieval and document-scope external projection are
   unverified.
3. **Authorization matrix partial.** A multi-turn request omitted a
   retrievable memory. Seven-scope projection, full-document limits,
   recipient/configuration changes, in-flight revoke and cancellation need
   additional captured-request tests.
4. **Provider administration checklist partial.** Do not claim all 25
   management operations and ordinary-user denial cases were exercised.
5. **Full regression incomplete.** Seven known SQLite-dependent
   `test_personal_work.py` failures remain; focused suites and a separate
   PostgreSQL concurrency case passed.
6. **No real supplier configured.** Official endpoints, DNS/TLS/auth, prices,
   quotas, real generation quality and billing remain unverified. No real
   supplier key was supplied or sought.
7. **R13-07 historical/Worker matrix.** This run checked Core/Web health and
   login rendering only; it did not alter or automate against the daily
   account, Worker or GTE.

Release decision remains **PARTIAL / NOT READY FOR REAL-PROVIDER TEST** until
the required independent Worker/GTE, authorization and administration gates
are closed or explicitly waived.
