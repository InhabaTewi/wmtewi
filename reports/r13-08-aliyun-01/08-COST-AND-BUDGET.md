# Cost, usage and budgets

The successful contract response with reported usage recorded 17 input
tokens, 9 output tokens and 26 total tokens. A response without usage was
marked estimated: token counts and actual cost remained unknown, and a
non-zero reservation was retained rather than recording a false zero-cost
success.

The live admin page showed 14 synthetic ledger rows (6 succeeded, 7 failed,
1 cancelled); 5 rows had token totals and 9 had unknown cost. Unknown costs
were rendered as unknown, not zero.

Failure scenarios exercised against the isolated contract service included
HTTP 401/403/429/500, wrong model (404), invalid JSON, read timeout and
cancellation. Each produced a failure/cancellation ledger outcome. The
PostgreSQL cross-model concurrent budget test passed independently after its
test threshold was corrected.

The implementation supports separate currencies without implicit exchange
conversion and records reported versus estimated usage distinctly. This run
does not claim the entire 15-case production PostgreSQL budget matrix,
all cross-currency combinations, or a real supplier invoice reconciliation
passed. No real charge was incurred.
