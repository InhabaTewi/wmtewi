# Cost and metering

No real model generation was sent. There are no vendor token counts, observed
charges, latency measurements or estimated generation costs to compare.

Use at most one model per vendor initially, concurrency 1, no automatic
inference retries, max output 512, and a verified reservation. Use vendor-side
run-wide spend limits of CNY 10 (4sapi) and CNY 5 (DeepSeek) or confirmed
equivalents, and an independent run-wide 40-attempt stop per provider. Product
model caps are daily; changing models or crossing midnight does not reset the
run-wide budget. An estimate is not a vendor invoice.
