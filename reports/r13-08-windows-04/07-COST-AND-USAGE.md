# 07 费用与用量

## 供应商汇总（本地账本，真实供应商）

| 供应商 | 调用 | 失败 | 输入Token | 输出Token | 缓存Token | 合计Token | 账本费用 | 无费用记录 |
|---|---|---|---|---|---|---|---|---|
| 4sapi | 38 | 0 | 4434 | 4440 | 0 | 8874 | ¥0.142354 | 0 |
| DeepSeek | 50 | 0 | 6532 | 3112 | 128 | 9644 | ¥0.043101 | 0 |

## 明细

| 用户 | 模型 | 模式 | 调用 | 输入 | 输出 | 费用(微CNY) | 平均ms | 最大ms | 价格版本 |
|---|---|---|---|---|---|---|---|---|---|
| 用户A | deepseek-flash | EXTERNAL_ONLY | 23 | 2985 | 1135 | 14800 | 659 | 2318 | deepseek-official-peak-20270102 |
| 用户A | deepseek-flash | HYBRID_AGENT | 3 | 309 | 197 | 2194 | 550 | 684 | deepseek-official-peak-20270102 |
| 用户A | deepseek-v4-pro | EXTERNAL_ONLY | 2 | 249 | 192 | 7425 | 1708 | 1747 | deepseek-official-peak-20270102 |
| 用户A | gpt-5 | EXTERNAL_ONLY | 2 | 227 | 918 | 47319 | 5892 | 6404 | 4sapi-gpt-official-x5-20270102 |
| 用户A | gpt-54-mini | EXTERNAL_ONLY | 23 | 2835 | 2117 | 58271 | 1875 | 2762 | 4sapi-gpt-official-x5-20270102 |
| 用户A | gpt-54-mini | HYBRID_AGENT | 10 | 1162 | 1277 | 33095 | 2236 | 4343 | 4sapi-gpt-official-x5-20270102 |
| 用户B | deepseek-flash | EXTERNAL_ONLY | 6 | 893 | 78 | 2410 | 438 | 563 | deepseek-official-peak-20270102 |
| 用户B | deepseek-flash | HYBRID_AGENT | 16 | 2096 | 1510 | 16272 | 921 | 1407 | deepseek-official-peak-20270102 |
| 用户B | gpt-54-mini | EXTERNAL_ONLY | 3 | 210 | 128 | 3669 | 2212 | 2668 | 4sapi-gpt-official-x5-20270102 |

## 平台对账

| 供应商 | 平台读数 | 换算 | 本地账本 | 差异 |
|---|---|---|---|---|
| 4sapi | total_used 由 381（探针后）增至 71557 quota | 71176 quota ÷ 500000 = ¥0.142352 | ¥0.142354 | -2 微 CNY |
| DeepSeek | 余额由 ¥259.24 降至 ¥259.21 | 余额仅显示到分 | 峰时价 ¥0.043101；空闲价折算约 ¥0.021551 | 在分位精度内一致 |

- 价格：4sapi x5 官方直连组 gpt-5.4-mini 输入 3.75 / 输出 22.5 / 缓存 0.375，gpt-5 输入 6.25 / 输出 50 / 缓存 0.625（CNY/百万 Token）；DeepSeek 峰时 flash 2 / 8 / 0.04，v4-pro 9 / 27 / 0.3。测试日为周六，DeepSeek 实际执行空闲价（峰时价的一半），本地账本仍按峰时价保守计费。
- 账本无未结算（非终态）调用，所有真实调用 metering=reported 且 cost_micros 非空，无重复计费，无供应商混淆（provider_id 与 price_version 一一对应）。
- 费用控制：每次调用先预约（reserved_micros）再结算；用户A 触发用户日调用上限后 7 次请求降级为本地回答、0 次外发；Web 管理端修改日上限后即时生效（BROWSER-ADMIN-TOGGLE-LIMIT PASS）。
- 测试期间临时调高的限额（用户日调用 80、mini/flash 64 次）已恢复为 25 与 32/32，contract-model 配置已恢复。
