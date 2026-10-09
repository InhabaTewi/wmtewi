# T09-20B Dialogue Card Schema Compatibility Report

## Defect

`/admin/dialogue-lab/cards` returned `500` after legacy import because some persisted `message_examples` values are historical pairs, while the existing response schema declares a list of strings. The failure blocked Dialogue Debug card and session loading.

## Fix

The card read adapter now projects every legacy pair into one readable string separated by a newline. Existing string examples are returned unchanged. Persisted cards are not rewritten, and no production database migration or data normalization was performed.

## Coverage

- Added regression coverage for a pair-shaped legacy example.
- Verified admin card listing returns `200` and projected string output.
- Verified a viewer receives `403` for the admin card endpoint.
- Focused card, Dialogue Debug, graph runtime, and Fixed QA suites passed: `20 passed`.

## Production verification

- Active Core card adapter processed all `4` cards without schema errors.
- Dialogue Lab card workspace loaded and showed the imported cards.
- Dialogue Debug session view loaded without the previous card/session loading failure.
- Anonymous card-endpoint request was denied with `401`.
- Graph-memory context remained available with `128` nodes.

## Data impact

Production database changed: NO. The compatibility fix is response-only.