# Windows-04 · 02-GIT-INTEGRATION

阿里云原始包 `b7c041e00d6bdd7e9f20e68f564e6252b90156db` 以 Windows-03 `c99a0e737b8c1f7ac22217dfd21b322763229f21` 为前置基线；部署 `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` 是包内祖先，之后仅有报告。校验 `git bundle verify`、单一正式 ref、原始 commit 和 Excel 脱敏。

Bundle SHA-256：`e36b86ef0d67adc78f4308da1485be13d76ce4d026443aa766c3655a4a98cbda`。
Patch SHA-256：`54fd495f3ff49891408e96a71edfee9b007248001a2399b66c6e3709e6fa2918`。

`integration/wmtewi-r13-07-aliyun-final` 正常推送 `b7c041e00d6bdd7e9f20e68f564e6252b90156db`。`integration/wmtewi-r13-07-daily-trial` 的验收代码 `375a055ba630027023375b767d38ec8c4d9cc7c6` 后为交付证据，远端头以 `git ls-remote` 验证为准；不合并 main，不强推。
