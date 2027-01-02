# 05 群聊与连续消息合并

## 规则实现（迁移 `20270105_0045`）

- 部署级群白名单仍是最外层闸门（`group_not_allowlisted`）。
- 每群独立策略：启用或停用、回复模式（`mention` / `mention_or_keyword` / `all` / `off`）、昵称关键词、冷却时间（可设置管理员绕过）、每分钟上限、用户白名单和黑名单。
- 触发方式：@未梦（`mention`）、引用未梦发出的消息（`quote_bot`，依据 `ChannelEvent.outbound_message_id`）、昵称呼唤（`nickname`，仅限句首呼唤，句中提及不触发）。
- 每个入站事件都会写入 `qq_event_traces`（决策加原因），Web 可以查看。
- 连续消息合并：窗口、最大等待和最大条数存于数据库策略，Web 可以修改。缓冲持久化在 `qq_inbound_buffer`（`BUFFERED/CLAIMED/CONSUMED/RECALLED/DISCARDED`），服务重启后会恢复处理。

## ch12 群聊 50 项（3 个合成群 G1/G2/G3，多个合成用户，两套规则）

| 轮次 | 结果 | 证据 |
|---|---|---|
| 首测 | **48 PASS / 2 FAIL** | [ch12-group.json](evidence/ch12-group.json) |
| `cfe634d` 部署后首次复测（Worker 尚在重连，请求落在重连窗口） | 0/2 | [attempt1](evidence/ch12-group-retest-cfe634d.attempt1-worker-reconnect-after-deploy.json) |
| 复测 | **2/2 PASS** | [ch12-group-retest-cfe634d.json](evidence/ch12-group-retest-cfe634d.json) |

原始 FAIL：G20（连续多人对话）、G46（多群加私聊并发）。两例的第 3 个请求都收到真实 **HTTP 503 “Local inference job timed out”**。

- 根因：Worker 正在服务其他任务时，排队中的 GPU Pool 任务在 5 秒领取超时后就被判定过期。
- 修复 `cfe634d`：排队任务最长等待 45 秒。
- 另有 `8d843bb`：Worker 的领取读取超时限定为 wait+15 秒，避免 Core 重启后领取停滞（即第二行复测首次失败的原因）。

首测轨迹统计：

| 决策 | 原因 | 次数 |
|---|---|---|
| replied | mention | 25 |
| replied | nickname | 3 |
| replied | quote_bot | 1 |
| batched | merged_into_batch | 5 |
| ignored | not_addressed | 11 |
| ignored | group_cooldown | 2 |
| ignored | user_not_allowlisted | 2 |
| ignored | user_blocklisted | 2 |
| ignored | duplicate_buffered / bot_self_event / known_bot_sender / group_not_allowlisted / group_disabled | 各 1 |
| recalled | message_recalled | 1 |
| unsupported | unsupported_segment | 2 |
| failed | provider_unavailable | 2（即 G20/G46 的 503） |

29 条回复和 29 条外发一一对应，目标全部正确，回复全部来自真实 Qwen。未出现不该回复而回复（闲聊、句中提及、他人 @、非白名单、黑名单、冷却、停用群均被忽略）。

## ch13 连续消息合并 12 项：**12/12 PASS**

[ch13-batching.json](evidence/ch13-batching.json) 覆盖的场景：

- 规格用例（三条短消息合并为一次回复）
- 窗口内 2 条或 5 条
- 超过最大条数（7 条）被切分
- 超过最大等待（每 0.8 秒一条，共 6 条）
- 中途撤回（撤回内容不进入合并）
- 群内多人交替
- 同一用户在不同群
- 窗口内重复上报
- Web 将窗口从 400ms 改为 2500ms 立即生效
- 合并期间紧急停止
- **服务重启后缓冲恢复**（轨迹原因 `recovered:private`，恢复路径经出站发出 1 条，因此外发 17 条，HTTP 回复 16 条）

轨迹：merged_into_batch 23、replied 17、stopped 2、recalled 1、duplicate 1。
