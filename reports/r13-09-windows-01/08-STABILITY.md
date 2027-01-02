# 08 稳定性与持续联调

## 持续负载（ch16，规格要求 ≥900 秒、≥200 条消息、≥30 次推理）

驱动：`scripts/r13_09_w01_real_acceptance.py soak --seconds 960`。统计：[scripts/r13_09_w01_soak_analysis.py](../../scripts/r13_09_w01_soak_analysis.py)。两次运行的原始数据都已保留。

| 指标 | 第一次（`18c635c`） | 第二次（`608c25c`，修复后） |
|---|---|---|
| 实际持续 | 961.2 s | 962.5 s |
| 合成消息 | 435 | 435 |
| HTTP | 435×200，500 为 0，503 为 0 | 435×200，500 为 0，503 为 0 |
| 接入动作 | ignored 318 / reply 117 | ignored 320 / reply 115 |
| 真实 Qwen 任务 | 117 SUCCEEDED（`r13-09-web-01`），过期 0 | 115 SUCCEEDED（`r13-09-web-01`），过期 0 |
| 模拟外发 | 117；重复原始事件 0，重复外发 ID 0，错误目标 0，自回复 0 | 115；均为 0 |
| 紧急停止（t≈487 s） | 6.1 s，停止期间外发 0 | 6.2 s，停止期间外发 0 |
| 会话串用（跨用户或跨群） | 0 | 0 |
| **撤回后仍回复** | **2 / 15（竞态，FAIL）** | **0 / 15** |
| 领取等待 p50 / p95 / max | 0.39 / 3.78 / 7.29 s | 0.39 / 4.27 / 5.90 s |
| 模型运行 p50 / p95 / max | 3.09 / 5.08 / 7.34 s | 3.44 / 6.88 / 7.94 s |
| 客户端回复延迟 p50 / p95 / max | 5.35 / 9.66 / 15.13 s | 6.18 / 10.01 / 11.90 s |
| 未领取队列峰值 | 2 | 2 |
| GPU 峰值 / 最低剩余 / 利用率 | 12442 MiB / 20165 MiB / 90% | 12494 MiB / 20113 MiB / 96% |
| 真实 QQ 外发 | 0 | 0 |

证据：

- 第一次：[ch16-soak.attempt1-recall-race.json](evidence/ch16-soak.attempt1-recall-race.json)、[summary](evidence/ch16-soak-summary.attempt1-recall-race.json)
- 第二次：[ch16-soak.json](evidence/ch16-soak.json)、[summary](evidence/ch16-soak-summary.json)

被忽略消息中，`user_not_allowlisted` 121 次来自 ch12 为 G3 配置的用户白名单。这属于预期，不是误判。

## 第一次持续负载发现的缺陷：撤回竞态（`608c25c`）

- 现象：15 次撤回中有 2 次，撤回通知先于原消息被处理（`recall_not_pending`），约 4 秒后原消息到达，仍被回复（message_id 88036816、88036832）。
- 根因：OneBot webhook 投递是并发的，不保证先后顺序；旧代码只会撤回已缓冲的消息。
- 修复：撤回时若找不到对应的缓冲行或 ChannelEvent，就按确定性 `raw_event_id` 写入 `RECALLED` 墓碑；之后同 ID 的消息以 `recalled_before_arrival` 忽略。并发写入冲突时回退到 `recall_buffered`。`buffer_inbound` 遇到唯一约束冲突时返回 False，不再产生 500。
- 单元测试：`test_recall_that_overtakes_its_message_prevents_the_late_reply[0|800]`，旧代码失败，新代码通过。
- 真实复测：[ch16-recall-race.json](evidence/ch16-recall-race.json)，**13/13 PASS**。
  - 群聊 5 次、私聊 5 次“撤回先到”均无回复、无外发（轨迹 `recall_before_message` 10 次、`recalled_before_arrival` 10 次）。
  - 正常顺序撤回仍然有效。
  - 墓碑之后的新群聊和私聊消息正常回复。
- 第二次持续负载中：早到撤回 7 次。1 次正好拦截了随后到达的消息；另外 6 次对应的消息此前已因 `user_not_allowlisted` 被忽略，只留下墓碑。
- 限制：每个找不到目标的撤回都会留下一行空载荷墓碑，数量很小，不会被重新处理。

## 全部根因修复（均由真实测试发现）

| 提交 | 发现于 | 根因 | 复测 |
|---|---|---|---|
| `cfe634d` | ch12 G20/G46 真实 503 | Worker 忙时，排队任务在 5 秒领取超时后过期 | 2/2 |
| `8d843bb` | 部署后复测 | Core 重启后 Worker 领取读取无上界而停滞 | 通过 |
| `b32ed22` | ch14 K16–K20 | 内部网络 CNI portmap DNAT 黑洞 | 20/20 |
| `41edc99` | ch14 K01/K02 | 宠物名规则不覆盖“我家的猫叫” | 20/20 |
| `18c635c` | ch14 GTE 断开 | 无主体会话等待个人 GTE 超时 | 20/20 |
| `608c25c` | ch16 持续负载 | 撤回早于消息到达 | 13/13，第二次持续负载撤回回复 0 |

## 自动化回归

| 范围 | 代码 | 结果 |
|---|---|---|
| 后端全量 pytest | `18c635c` | 899：891 passed、8 skipped、0 failed |
| 后端全量 pytest（junit） | `608c25c` | **901：893 passed、8 skipped、0 failed**（188 s） |
| Web `npm run build` | `2733dfd` 起无 Web 变更 | 成功 |
| Web vitest | 同上 | 15 个文件，43 项通过 |
| Web lint | 同上 | 0 error，31 warning（既有） |

8 个 skipped 均为既有的环境条件用例：4 个需要指定的空 PostgreSQL 一次性库，1 个需要私有 Chromium 和生产 Web 构建，3 个需要 Linux SSH 主机文件系统。本轮没有弱化任何断言。
