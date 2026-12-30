# WMTEWI R12-AB-02 Browser Acceptance

## Harness

- Chromium, isolated FastAPI at `127.0.0.1:8009`, Vite at `127.0.0.1:5174`.
- Actual local Qwen and GTE calls; private SQLite database and synthetic admin/channel sessions.
- QQ outbound disabled. The test only wrote synthetic review and Outbox records.
- Raw evidence: `browser-live-evidence-mobile.json`. A prior successful desktop-only run is also retained as `browser-live-evidence.json`.

## Results

### Desktop passive reply

- Ingested a synthetic message and observed four valid Qwen candidates.
- Verified the frozen session memory and GTE-retrieved `AZ-7314` chunk.
- Selected a candidate, edited it, refreshed, and recovered the draft.
- Confirmed the edited text; the test claimed the synthetic Outbox row and submitted a synthetic `sent` result with a stable synthetic message ID.
- Reloaded and verified the persisted sent state.

### Proactive review

- Created an active-speech review using the existing review path and real Qwen.
- Verified four valid candidates and no Outbox before human approval.
- On the 390px viewport, selected and edited a candidate, refreshed to recover the draft, and confirmed it.
- The result was a pending synthetic Outbox row; no sender claimed it and no QQ message was sent.

### Mobile viewport

- Tested at 390x844 with no horizontal overflow.
- Candidate display, selection, text edit, refresh recovery, confirmation, and persisted Outbox state were verified.

## Evidence boundary

This is a real browser/API/model integration test on local loopback services, not a production deployment, real QQ delivery, Windows Worker inference, or proof of long-term user satisfaction.
