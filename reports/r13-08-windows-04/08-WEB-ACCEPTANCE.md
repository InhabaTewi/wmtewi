# 08 Web 验收

最终有效运行：**w04-5b3573，13/13 PASS**（用户B，R13-08 候选 Worker + 真实供应商，无头 Chrome，不打开用户浏览器）。

| 用例 | 状态 | 耗时ms |
|---|---|---|
| ADMIN-CATALOG | PASS | 530 |
| ADMIN-PROBE | PASS | 246 |
| ADMIN-TOGGLE-LIMIT | PASS | 1456 |
| ADMIN-USAGE-COST | PASS | 552 |
| USER-LOCAL | PASS | 13096 |
| USER-EXTERNAL-4sapi | PASS | 2581 |
| USER-EXTERNAL-deepseek | PASS | 1014 |
| USER-HYBRID-MANUAL | PASS | 3009 |
| USER-HYBRID-OFF | PASS | 1902 |
| USER-REVOKED-BLOCKED | PASS | 2227 |
| USER-USAGE | PASS | 261 |
| USER-REFRESH | PASS | 626 |
| USER-CANCEL | PASS | 2750 |

## 历次运行

| 运行 | PASS/总数 | 说明 |
|---|---|---|
| w04-819c01 | 0/1 | 作废或被后续运行取代 |
| w04-79783a | 3/8 | 作废或被后续运行取代 |
| w04-e01e93 | 3/4 | 作废或被后续运行取代 |
| w04-0fc010 | 4/4 | 作废或被后续运行取代 |
| w04-eab2de | 5/7 | 作废或被后续运行取代 |
| w04-458de4 | 7/13 | 作废或被后续运行取代 |
| w04-e5d35b | 10/13 | 作废或被后续运行取代 |
| w04-5ac11e | 4/4 | 作废或被后续运行取代 |
| w04-0593af | 12/13 | 作废或被后续运行取代 |
| w04-5b3573 | 13/13 | 最终有效 |

- 作废原因：本地 GPU 链路故障期间（503 与孤儿进程）助手消息无法生成；测试脚本时序问题——新建会话后 `selectSession()` 清空刚填写的草稿、授权预览异步返回覆盖“当前问题”勾选、重复注册 dialog 处理器、用量请求未返回即读取。
- 修正：等待 `POST /user/sessions` 201 与控件可用后再输入；统一 dialog 处理；用量检查等待同时包含 token 与 CNY 的用量行。未修改任何产品代码。
- 每个页面检查均扫描 Key 片段，0 命中。
