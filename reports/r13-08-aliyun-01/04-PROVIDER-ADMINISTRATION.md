# Provider administration

The deployed Web was used to create a `CONTRACT_PROVIDER` entry and its
`contract-model`; the model-list HTTPS probe succeeded. The Provider remains
clearly identified as a contract service. The candidate's active test model
is `contract-model`; temporary failure-test models were disabled after use.

The contract probe verifies TLS and hostname validation through an explicit,
protected test-certificate trust anchor. It does not establish trust in a
commercial Provider CA. Secrets are injected through protected deployment
configuration; the Web/API do not return secret values to the client or store
them in browser persistence.

The actual admin page expanded and displayed 14 synthetic call records:
6 succeeded, 7 failed and 1 cancelled. Five records had reported token counts;
nine had unknown cost, which the page displayed as unknown rather than zero.
The page displayed safe failure diagnostics including `upstream_401` and
`upstream_429`. This confirms ledger visibility for the current candidate,
not every detailed failure case or all 25 administration controls.

**Administration acceptance is partial.** Creating the Provider/model and
using the selected model were observed. The complete 25-item checklist
(including every edit/disable, timeout, pricing, budget, concurrency,
statistics and ordinary-user denial case) was not executed end-to-end in this
run. Do not claim all administration controls passed.

No real Provider API key was supplied. No real commercial endpoint was called.
