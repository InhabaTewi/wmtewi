# Four-Candidate Regression

## Original AB-02 context

The v3 and v4 archived matrices contain seven scenarios and record 21 context messages per scenario, but contain no message/history arrays. The exact 21-message contents therefore cannot be reconstructed from these artifacts without inventing context. No claim of an original-context rerun is made. The archived full-context baseline remains 4/7.

The earlier Desktop 02 report records a real-Qwen prompt-only run at 7/7 and an independent synthetic run at 10/10 (17 calls total, one call per case, no retries or copying). These are not substitutes for the missing original histories.

## Diversity assessment

The stored results passed string-distinctness validation. That does not establish semantic diversity. The Desktop 02 report records qualitative concerns in two cases and leaves human semantic adjudication partial. Candidate-generation code was not changed in Desktop 03, and no new candidate output was generated.

| Metric | Result |
|---|---|
| Exact AB-02 21-message rerun | BLOCKED: original histories unavailable |
| Prompt-only preserved cases | 7/7 (prior D02 evidence; reconstructed context) |
| Independent synthetic cases | 10/10 (prior D02 evidence) |
| Semantic diversity review | PARTIAL |
