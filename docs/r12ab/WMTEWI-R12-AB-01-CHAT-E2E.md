# WMTEWI R12-AB-01 Chat E2E

## Result

**PARTIAL product acceptance; PASS for the synthetic browser/API workflow.** This
was a real Chromium session against a local Vite frontend and a local FastAPI
service backed by a fresh synthetic SQLite database. The four candidate drafts,
Persona, memory, knowledge result, and transport receipt were synthetic. No Qwen
inference or QQ transport was invoked.

## Recorded workflow

Evidence: [sanitized HTTP/browser evidence](WMTEWI-R12-AB-01-CHAT-E2E-EVIDENCE.json)

1. `POST /channels/qq/review/events` returned HTTP 202, `action=review`, and
   `status=review_pending`. Synthetic event ID:
   `3618acd4-5c1b-410c-9c55-2e5212259a96`.
2. `GET /admin/r12/reviews/{event_id}` returned HTTP 200 with four distinct,
   valid candidates and the frozen context. The context included synthetic
   Persona `inaba-1/r12ab-http-e2e-v1`, a confirmed session memory reference,
   and an unbound-public synthetic knowledge chunk (score 0.93).
3. Chromium rendered all four candidates at 1280 px. Candidate
   `c00dab88-0512-4562-8b51-0725dd9b9d62` (display order 2) was selected and
   edited to a synthetic final response.
4. The edit and selection survived a page reload from browser local storage.
   The test then clicked the final-confirm action. Persisted decision was
   `decision_kind=edited`, `send_requested=true`, and Outbox status `pending`.
5. The synthetic consumer claimed Outbox row
   `b641dda9-b853-491d-83c0-ae6ecef0032a`; readback showed `sending`. The
   synthetic result call changed it to `sent` with external message ID
   `synthetic-browser-message-b641dda9-b853-491d-83c0-ae6ecef0032a`. A later
   event readback retained this ID. This is a fake receipt, not a delivered QQ
   message.
6. A proactive intent created a separate `review_pending` event
   `9fef0744-399a-4e6c-a1c7-33ef3b2c0053` with no Outbox item.
7. At 390 px, the browser test verified `document.documentElement.scrollWidth <=
   window.innerWidth`.

The evidence JSON contains the synthetic candidate rows, context snapshot,
decision, Outbox claim/result, proactive event, and actual HTTP method/path/status
observations. The test only stores synthetic data and never records authorization
headers.

## Not covered

- Real local Qwen generation, candidate quality/diversity, and latency.
- Live GTE embedding generation or retrieval. The live test uses a synthetic
  knowledge provider; unit tests exercise the public-knowledge injection path.
- Real QQ group/private send, duplicate delivery behavior at QQ, or QQ account
  permissions.
- Production/staging deployment or existing user conversation recovery.
