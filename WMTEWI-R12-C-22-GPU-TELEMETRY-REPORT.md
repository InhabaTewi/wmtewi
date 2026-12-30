# WMTEWI R12-C-22 GPU Telemetry Report

## Fix

The failure was reproduced on Windows PowerShell: wrapping a `System.Collections.Generic.List[object]` with the legacy `@($records)` expression raised `System.ArgumentException`. The collector now converts the list with `ToArray()` before JSON serialization.

Each sample is serialized to a UTF-8 JSONL journal and flushed, including a durable stream flush, before the next interval. The final JSON is written to a temporary file and atomically renamed after collection. Unsupported readings remain `null`; they are not replaced with zero.

## Verification

- Self-test: 61 synthetic records serialized and round-tripped; the legacy exception was reproduced; `N/A` remained `null`; one journal row was readable before finalization; `nvidia-smi` was not called by the self-test.
- Interruption test: the collector was stopped after five flushed samples. All five JSONL records remained parseable and sequential; no final JSON or temporary JSON was present, as expected.
- Targeted tests: 27 passed across Worker supervisor, tunnel, job journal, GTE supervisor, and GPU telemetry tests.
- Full suite: 151 passed, 2 warnings.

## Thirty-minute measured run

The real collector recorded 61 `nvidia-smi` samples for an NVIDIA GeForce RTX 5090 over 1,800.055 seconds (timestamps span 1,800.010 seconds). The final JSON and journal parsed, sequence numbers were continuous, and their counts matched.

| Metric | Observed range |
|---|---:|
| VRAM total | 32,607 MiB |
| VRAM used | 24,405–25,847 MiB |
| VRAM free | 6,255–7,697 MiB |
| GPU utilization | 8–18% |
| Temperature | 33–34 °C |

All 61 measured rows contained numeric values for these metrics; missing values are still represented as `null` by the parser and regression test.

Local-only evidence:

- Final JSON SHA-256: `9a96980e9feefe6a1854b8439bcaf8decde5c4d89c06d30a4204b99f73a7da7e`
- JSONL journal SHA-256: `523ef2e050dde9b2caf0c0a281db16a48eca7d04f28f8aa1e24a906ba5be8cc6`
- Interrupted-run journal SHA-256: `88ea9d8ee5593fcd454dcdd71d88ed847cd94be491839405781a501337219a2d`

Raw local evidence is under the ignored `evidence/c22/` directory and was not pushed.
