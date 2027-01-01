# R13-08 Aliyun final report

## Final decision

**PARTIAL — not ready for real-provider integration.** Isolated deployment,
0043 migration, contract HTTPS path, selected Web flows and focused regressions
are evidenced. Missing local Worker and GTE, partial authorization/admin
matrices, and known full-suite SQLite failures prevent the requested complete
acceptance verdict.

No production switch, real-provider call, real user-data transfer, R13-07
database migration, or R13-07 account/Worker change occurred.

## Answers to the 25 required questions

1. **Core SHA:** `6f1d18aafe5f68e23fe37ed88f926f8b499df58a`.
2. **Web version:** build SHA
   `b6952a1f973431dfaecb17a9cba46439875389a` in `build-info.json`; `/tewi/`,
   API base `/tewi`, assets `index-Cp3PRiVL.js` and `index-DSYKNRXQ.css`.
3. **0043:** yes, isolated PostgreSQL upgrade, repeat, downgrade guard and
   backup/restore were checked.
4. **R13-07:** Core at `25226` and Web at `25227/tewi/` responded; both report
   their expected deployed build. No daily account was used.
5. **Three modes:** all three are present in the real Web. Not all mode
   behavior passed; see answers 10–12.
6. **Add Provider:** yes, creation of a contract Provider was exercised;
   full edit/disable matrix is incomplete.
7. **Select model:** yes, `contract-model` was selected for contract chat.
8. **Third-party OpenAI-compatible URL:** supported by the managed endpoint
   configuration; no real supplier endpoint was tested.
9. **Secret configuration:** protected deployment-side secret injection;
   values are not returned to the browser or written to business DB/logs.
10. **LOCAL_ONLY zero external:** yes for the tested unavailable-Worker case;
    it returned 503 and the contract request count did not change.
11. **EXTERNAL_ONLY offline Worker:** yes for the authorized synthetic
    contract-chat case; response/history persisted through refresh.
12. **HYBRID_AGENT local final answer:** not verified; no local Worker is
    registered, and the final local answer was unavailable.
13. **Authorization constrains request:** demonstrated for current-question
    projection, missing/revoked grants and one User B memory grant; seven-scope
    and edge-case matrix is partial.
14. **Private memory default:** no memory was sent in the tested
    current-question-only request without a memory grant.
15. **Private knowledge default:** default-deny policy remains; actual
    retrieval/projection is not verified because private GTE is unavailable.
16. **Revocation:** tested grant revocation rejected the next request before
    Provider receipt.
17. **User cost limit:** supported and covered by focused implementation tests;
    full production budget matrix is incomplete.
18. **System cost limit:** same-currency aggregate limit is implemented; the
    independent PostgreSQL concurrent test passed. Full boundary matrix is
    incomplete.
19. **Self-service password:** yes; wrong-current-password rejection,
    successful change and session invalidation were tested with synthetic B.
    Original B credential was restored; A remained authenticated.
20. **Reachable suppliers:** only the isolated HTTPS `CONTRACT_PROVIDER`
    model-list endpoint is verified. No commercial endpoint is verified.
21. **Real supplier calls:** none.
22. **CONTRACT/MOCK:** the active model is the synthetic `contract-model`;
    no mock or contract result is reported as commercial inference.
23. **Windows next step:** after explicit approval and closure of release
    gates, use a separate R13-08 tunnel/Worker/GTE socket with the pinned SHA;
    do not compete with or modify R13-07's GPU/Worker.
24. **Provider details needed:** approved vendor and hostname/region, protocol,
    model ID, secret reference through protected operations, pricing/currency,
    quotas and explicit connectivity/paid-test authorization.
25. **Ready for real-provider integration:** no. Hybrid, GTE/document scope,
    full administration/auth matrices and regression issues remain open.

See the companion deployment, migration, authorization, budget, Web,
regression and handoff reports in this directory. The private delivery
manifest—not this report—records the final report commit SHA and checksums for
the Git bundle and patch.
