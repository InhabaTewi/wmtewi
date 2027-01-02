# External data and budgets

Only synthetic consent markers were inspected inside the isolated receiver. Reports contain presence/absence
checks, not raw wire capture, private payloads or credentials. `FAIL` is not treated as evidence of leakage
unless a forbidden marker actually reached the receiver.

| Scope | Result |
| --- | --- |
| Current question | PASS |
| User-authored session history | PASS |
| Long-term memory | PASS |
| Retrieved knowledge chunks | PASS |
| Selected full document | PASS |
| Display profile | PASS |
| Simplified persona | PASS |

- Forbidden marker checks: 138; observed matches: 0.
- Budget cap (`E18`), no grant (`E19`), and grant revocation (`E20`) were tested. Error/timeout cases distinguish
  upstream return and local admission. Minimum external reply recorded 26 reported tokens and configured
  cost estimate; that is not an actual charge.
- External-only with candidate GPU offline: `PASS`.
- Stale consent after a model or provider change: 4/4 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN.
- Cancellation before dispatch: `PASS`; cancellation after actual
  HTTPS send: `PASS`. Previously transmitted bytes are not recalled;
  the latter verifies no committed messages and cancelled accounting.
- Grant withdrawal while the live request waited in the GTE queue: `PASS`.
  Core HTTP `403`; receiver matches
  `0`.
- A selected file is separate from retrieved chunks. The scoped full-document authorization is checked
  without requiring chunk authorization; the no-consent case still refuses without an outbound call.
- New synthetic account password change / prior-session invalidation: `PASS`.
  No old production password was fetched or replayed.
