# Data authorization and outbound projection

All data used was synthetic. Request-body captures from the isolated
`CONTRACT_PROVIDER` were used as evidence; no R13-07 user data or real
Provider traffic was sent.

Verified cases include:

- A current-question-only authorized request contained the question without
  the user's synthetic memory.
- Missing authorization and revoked authorization were rejected with 403 and
  did not reach the Provider.
- Session/account grant and revocation behavior was exercised. A synthetic
  User B memory appeared only in a matching User B request after the relevant
  one-time grant; User A's memory did not appear.
- History and selected-document scope were observed in a synthetic request,
  but private GTE is unavailable, so this does not establish a successful
  document-indexing/retrieval workflow.
- Internal management configuration and credentials were not placed in
  outbound request bodies.

Acceptance is partial. A prior multi-turn request carried history/document
context but did not carry an otherwise retrievable memory; the reason is
unresolved. Successful outbound verification for all seven categories,
full-document versus excerpt boundaries, recipient/model changes, waiting
period revocation and cancellation during generation is not complete.

Default-deny behavior for personal memory/knowledge is retained; no claim is
made that every projection edge case has passed live acceptance.
