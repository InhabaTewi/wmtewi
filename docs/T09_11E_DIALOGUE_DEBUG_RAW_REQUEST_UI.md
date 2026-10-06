# T09-11E-2 Dialogue Debug / Raw Request UI

## Admin UI

Dialogue Debug is implemented as an admin-only Dialogue Lab workspace. It provides a debug-session list, create action, session detail, card switch, explicit phrase-gated clear, and a ChatService-backed debug composer. The composer supports permitted send-time provider/model overrides.

## Safe Result Views

The result UI provides context summary, a collapsed raw-debug summary, trace, provider, model, runtime, and timing. Raw-debug output is redacted only: the UI displays derived counts, roles, lengths, and hashes. It does not display raw prompts, full system prompts, provider keys, or full memory/knowledge text.

## Browser Completion Gate

Playwright browser E2E validates the administrator workflow, ordinary-user denial, redaction, and the 390px layout. Frontend-testable features are complete only after browser E2E / Playwright validation.