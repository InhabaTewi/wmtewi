# WMTEWI R12-AB-01 Persona Verification

## Code-path findings

- Review ingestion freezes the active Persona ID and version with the event.
- Candidate generation reuses that frozen system prompt and appends the safety
  policy; retrieved knowledge is explicitly treated as evidence, not instructions.
- Session history and confirmed memory are included only when the stored QQ
  session identity matches the incoming channel user.
- Proactive review uses the selected active Persona and the same safety policy.
- No Persona activation or production configuration change was made.

## Evidence boundary

The isolated HTTP harness used synthetic Persona `inaba-1`, version
`r12ab-http-e2e-v1`, with synthetic prompt text. It proves that a version can be
frozen into the review context, not that the Persona is the currently approved
production Persona or that Qwen follows its voice.

The active Persona version used by C20, equality between Web/Core runtime
configuration, character consistency across LOCAL_ONLY/EXTERNAL_ONLY/HYBRID_AGENT,
and any Persona rollback procedure were not independently inspected or run.

Status: `PERSONA_VERSION_CORRECT=NOT_TESTED`; no production Persona was activated.
