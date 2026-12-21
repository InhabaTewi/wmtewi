# WMTEWI R12-AB-02 Persona Quality

## Observed version

- Candidate Persona: `inaba/r12b-synthetic-001`.
- Prompt fingerprint: `7d0252b389f2b69c1c1e7574bd4c7ac875c6b7896a7c130e2aa0a7cc2fc548bf` (synthetic prompt only).
- Both passive and proactive browser Traces recorded Persona context.

## Findings

- The real model followed the synthetic knowledge and memory context in the successful cases.
- One no-follow-up scenario produced four valid responses without a question in the final prompt-strategy matrix.
- The model's behavior is not consistent enough to certify the canonical character voice: the multi-scenario run had duplicate sets, and a reverted prompt experiment reintroduced unnecessary questions.
- The synthetic Persona is not evidence of the approved production Persona, nor did this task activate any production version.

## Status

`PERSONA_ACTUAL_VERSION=PARTIAL`. Canonical Persona parity, production/Web/Core version parity, and quality across all model modes remain NOT_TESTED. Any candidate Persona changes require isolated review and must not be activated in production by this work.
