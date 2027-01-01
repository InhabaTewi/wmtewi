# Web acceptance

The rebuilt R13-08 Web returned HTTP 200 at `/tewi/`, rendered the login form
in Chromium, loaded the corrected base/API paths and advertised the expected
build SHA. The R13-07 Web at `127.0.0.1:25227/tewi/` also rendered its login
form; its Core remained healthy.

Additional real-Web checks with synthetic users:

- EXTERNAL_ONLY contract chat completed and persisted across refresh.
- Upload attempt showed the explicit `Private GTE indexing is not configured`
  error; it created no indexed document and did not add a Provider request.
- Password form rejected an incorrect current password, accepted the
  correct password, revoked the old User B session and did not invalidate
  User A. The original synthetic User B credential was restored and verified.
- The admin call ledger rendered the 14 synthetic records and safe failure
  codes such as `upstream_401` and `upstream_429`.

The 25-item Provider administration checklist, full knowledge-document
details/version/retry/task-isolation matrix, TTS offline/voice display and all
R13-07 historical UI cases were not completed. No daily R13-07 account was
used or modified.
