# Three mode product paths

| Mode | Matrix |
| --- | --- |
| LOCAL_ONLY | 30/30 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| EXTERNAL_ONLY | 20/20 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |
| HYBRID_AGENT | 40/40 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN |

First complete matrix: Local `30/30`, External `16/20`,
Hybrid `35/40`. The latest rows include scoped retests; original failures are
preserved in the workbook. The default contract model was not re-budgeted for long inputs.

Minimum Local `PASS`, External `PASS`, Hybrid `PASS`.
The previous hybrid browser-selector timeout remains in the workbook. The isolated HTTPS fixture originally
returned a `speech` object for `json_object` reference requests. Contract fixture revision `eca91f77dc14c1081db1d4cf3e8a133e2dea6a20` now emits
`analysis/uncertainty` for the actual reference system message; two live adapter probes passed. Product
routing and Qwen answers are not hard-coded.

Actual manual-reference trace: `896fa859-aecd-4202-b2e7-817ccb0a3c59`. Final model: `qwen-test`.
Final historical arithmetic response (verbatim):

> 1234 乘以 5678 的计算结果如下：
>
> $$1234 \times 5678 = 7,006,652$$
>
> 您提供的参考数据中显示的数值（7006652）与计算结果一致。

Ordinary hybrid calls with external reservation: 0/10
observed casual cases. Manual external reference succeeded in
15/15 cases.
Successful hybrid rows prove the final Job was claimed by the real Windows Worker.

| Mode | End-to-end latency (multiple test phases) |
| --- | --- |
| LOCAL_ONLY | n=30, P50=2363 ms, P95=3791 ms, max=4105 ms |
| EXTERNAL_ONLY | n=20, P50=139.5 ms, P95=553 ms, max=2159 ms |
| HYBRID_AGENT | n=40, P50=2594.5 ms, P95=4227 ms, max=5832 ms |
