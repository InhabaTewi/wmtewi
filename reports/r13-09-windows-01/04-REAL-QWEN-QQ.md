# 04 真实 Qwen × QQ 私聊

链路：合成 OneBot v11 事件 → R13-09 Core webhook（阿里云）→ QQ 规则和合并 → ChatService → GPU Pool 任务 → Windows Worker `r13-09-web-01` → 本地 Qwen3.5-9B（别名 `qwen-test`，RTX 5090）→ 出站发送器 → 合成 OneBot 契约容器（只记录外发，不连接 QQ）。

每个用例都从数据库取证：`channel_events` 关联 `interaction_traces.payload.provider/model_id` 和 `inference_jobs`（状态、领取 Worker）。凡是回复不是来自 `gpu-pool` Qwen 任务的用例，判定一律强制改为 FAIL（`apply_db_checks`）。逐字回答见 Excel 的“真实模型逐字回答”页。

## 结果

| 轮次 | 结果 | 证据 |
|---|---|---|
| ch11 首测（30 项） | **27 PASS / 3 FAIL** | [ch11-private.json](evidence/ch11-private.json) |
| ch11r 首次复测（脚本 SQL 类型错误，非产品问题） | 1 PASS / 3 FAIL | [ch11r-…attempt1-driver-sql-error.json](evidence/ch11r-memory-retest.attempt1-driver-sql-error.json) |
| ch11r 记忆复测（4 项） | **4 PASS** | [ch11r-memory-retest.json](evidence/ch11r-memory-retest.json) |

ch11 的全部 30 个用例均通过真实模型核验（`all_replies_real_qwen`）。24 条回复全部来自 `gpu-pool / qwen-test / r13-09-web-01`。

原始 FAIL 及处置：

- **P14 记忆召回前等待提取**：“记住：我最喜欢的饮料是桂花乌龙”这类没有确定性规则的表达，按设计进入**审核候选**，不会直接写成确定事实，所以测试里的等待超时。这属于期望设置错误。ch11r R14 改为断言“进入候选”，结果 PASS；R15 在 Web 确认候选后，新会话能召回，PASS。
- **P16 Web 修改后仍说旧值、P17 遗忘后仍提及**：长期记忆已正确更新或删除（ch11r R16/R17 在新会话和 QQ 中均使用新值、不注入已遗忘内容，PASS）。但**同一 QQ 会话的短期历史**里仍有旧对话，模型从历史中复述了旧值（逐字证据保留在 ch11）。这是**已知限制**：短期历史不会随记忆纠正或遗忘而清洗。

## 覆盖场景

打招呼、闲聊、幽默、三轮指代、连续短消息合并、引用、未绑定用户偏好、全局知识库、数学（`37×24=888` 正确）、技术问题、绑定用户显式记忆、召回、纠正、遗忘、用户结束对话、管理员紧急停止（不推理、不外发）、重复事件、撤回、英文、情绪安慰、长消息、图片（不支持，忽略）、空白消息、机器人自身事件、其他机器人事件、两个绑定用户独立会话。

## 示例（逐字，截取）

- P11 “37乘以24等于多少？直接告诉我结果” → “37 乘以 24 等于 888。”
- P15 “你还记得我最喜欢喝什么饮料吗？” → “诶？桂花乌龙吗？嘿嘿，当然记得啦！这可是你最喜欢的饮料呢。……”
- P16（FAIL 证据）“我最喜欢的饮料是什么来着？” → “……刚才脑子里突然闪过“桂花乌龙”的画面，结果一查记忆，原来你最喜欢的是**茉莉花茶**啊。……”（新值正确，但复述了历史里的旧值）
